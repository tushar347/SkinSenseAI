#!/usr/bin/env python3
"""Materialize SkinDisNet training files from the uploaded archives using manifests.
This script intentionally does NOT repack or redistribute DDI images.
Usage:
    python materialize_skindisnet.py --source-dir "D:\\Downloads\\SkinDisNet" --package-dir . --output-dir training_data/skindisnet
    python materialize_skindisnet.py --archive "D:\\Downloads\\SkinDisNet.zip" --package-dir . --output-dir training_data/skindisnet
Expected source-dir contains Preprocessed and Augmented folders, each with AD/CD/EC/SC/SD/TC directories OR ZIP files.
"""
import argparse, csv, json, shutil, zipfile
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--source-dir')
p.add_argument('--archive')
p.add_argument('--package-dir',default='.')
p.add_argument('--output-dir',required=True)
p.add_argument('--report',default=None)
a=p.parse_args()
if not a.source_dir and not a.archive or a.source_dir and a.archive:
    p.error('provide exactly one of --source-dir or --archive')
source=Path(a.source_dir) if a.source_dir else None
archive=Path(a.archive) if a.archive else None
package=Path(a.package_dir); out=Path(a.output_dir)

def candidates(code, aug):
    # Supports the chat-upload naming as well as normal local folders.
    names=[f'{code}(2).zip',f'{code}_augmented.zip'] if aug else [f'{code}.zip']
    dirs=[source/'Augmented'/code] if aug else [source/'Preprocessed'/code]
    zips=[source/n for n in names] + [(source/'Augmented'/n) for n in names] + [(source/'Preprocessed'/n) for n in names]
    return dirs,zips

def find_source(code,aug):
    dirs,zips=candidates(code,aug)
    for d in dirs:
        if d.is_dir(): return ('dir',d)
    for z in zips:
        if z.is_file(): return ('zip',z)
    raise FileNotFoundError(f'Could not find source for {code}, augmented={aug}')


def archive_member_candidates(row):
    code=row['class_code']; fname=row['filename']; member=row['archive_member']; aug=row['is_augmented']=='1'
    if aug:
        return [f'Augmented/{code}/{fname}', f'Augmented/{member}', member]
    return [f'Preprocessed/{code}/{fname}', f'Preprocessed/{member}', member]


def validate_archive_rows(rows, zf):
    names=set(zf.namelist())
    missing=[]
    for row in rows:
        if not any(candidate in names for candidate in archive_member_candidates(row)):
            missing.append({'sample_id': row['sample_id'], 'candidates': archive_member_candidates(row)})
    return missing


all_rows=[]
for split, manifest_name in [('train','skindisnet_train_manifest.csv'),('val','skindisnet_val_manifest.csv'),('test','skindisnet_test_manifest.csv')]:
    with open(package/'manifests'/manifest_name,encoding='utf-8-sig',newline='') as f:
        all_rows.extend([{**row, 'split': split} for row in csv.DictReader(f)])

if archive:
    with zipfile.ZipFile(archive) as zf:
        missing=validate_archive_rows(all_rows, zf)
    if missing:
        raise FileNotFoundError(f'{len(missing)} manifest files are missing from {archive}: {missing[:5]}')

report={'expected_samples': len(all_rows), 'materialized_samples': 0, 'missing_samples': [], 'invalid_samples': [], 'split_counts': {}, 'class_counts': {}}

for row in all_rows:
        split=row['split']
        code=row['class_code']; is_aug=row['is_augmented']=='1'; fname=row['filename']; member=row['archive_member']
        dst=out/split/code/fname; dst.parent.mkdir(parents=True,exist_ok=True)
        if archive:
            with zipfile.ZipFile(archive) as zf:
                source_member=next(candidate for candidate in archive_member_candidates(row) if candidate in zf.namelist())
                with zf.open(source_member) as rf, open(dst,'wb') as wf: shutil.copyfileobj(rf,wf)
        else:
            typ,src=find_source(code,is_aug)
            if typ=='dir':
                src_file=src/fname
                if not src_file.exists(): raise FileNotFoundError(src_file)
                shutil.copy2(src_file,dst)
            else:
                with zipfile.ZipFile(src) as zf, zf.open(member) as rf, open(dst,'wb') as wf: shutil.copyfileobj(rf,wf)
        try:
            from PIL import Image
            with Image.open(dst) as image: image.verify()
        except Exception as exc:
            report['invalid_samples'].append({'sample_id': row['sample_id'], 'path': str(dst), 'error': str(exc)})
            continue
        report['materialized_samples'] += 1
        report['split_counts'][split]=report['split_counts'].get(split,0)+1
        report['class_counts'][code]=report['class_counts'].get(code,0)+1

if a.report:
    Path(a.report).parent.mkdir(parents=True,exist_ok=True)
    Path(a.report).write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps({**report, 'output_dir': str(out)}, indent=2))
