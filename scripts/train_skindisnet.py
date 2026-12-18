#!/usr/bin/env python3
import argparse, json
from pathlib import Path
import torch
from torch import nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
import timm
from sklearn.metrics import f1_score, balanced_accuracy_score, classification_report

p=argparse.ArgumentParser()
p.add_argument('--data',required=True,help='Materialized directory with train/val/test subfolders')
p.add_argument('--model',default='efficientnet_b0')
p.add_argument('--epochs',type=int,default=15)
p.add_argument('--batch-size',type=int,default=32)
p.add_argument('--lr',type=float,default=3e-4)
p.add_argument('--out',default='runs/baseline')
a=p.parse_args()

device='cuda' if torch.cuda.is_available() else 'cpu'
out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
# Keep color changes conservative for dermatology; avoid aggressive color jitter.
train_tf=transforms.Compose([
    transforms.Resize((224,224)),
    transforms.RandomHorizontalFlip(p=0.5),
    transforms.RandomRotation(8),
    transforms.ToTensor(),
    transforms.Normalize([0.485,0.456,0.406],[0.229,0.224,0.225]),
])
eval_tf=transforms.Compose([
    transforms.Resize((224,224)),
    transforms.ToTensor(),
    transforms.Normalize([0.485,0.456,0.406],[0.229,0.224,0.225]),
])
train_ds=datasets.ImageFolder(Path(a.data)/'train',transform=train_tf)
val_ds=datasets.ImageFolder(Path(a.data)/'val',transform=eval_tf)
test_ds=datasets.ImageFolder(Path(a.data)/'test',transform=eval_tf)
train_loader=DataLoader(train_ds,batch_size=a.batch_size,shuffle=True,num_workers=4,pin_memory=True)
val_loader=DataLoader(val_ds,batch_size=a.batch_size,shuffle=False,num_workers=4,pin_memory=True)
test_loader=DataLoader(test_ds,batch_size=a.batch_size,shuffle=False,num_workers=4,pin_memory=True)

# Class-weighted CE because AD/SD are much smaller than CD/EC.
counts=torch.bincount(torch.tensor(train_ds.targets),minlength=len(train_ds.classes)).float()
weights=(counts.sum()/(len(counts)*counts)).to(device)
criterion=nn.CrossEntropyLoss(weight=weights)
model=timm.create_model(a.model,pretrained=True,num_classes=len(train_ds.classes)).to(device)
opt=torch.optim.AdamW(model.parameters(),lr=a.lr,weight_decay=1e-4)

def evaluate(loader):
    model.eval(); ys=[]; ps=[]; loss_sum=0.0
    with torch.no_grad():
        for x,y in loader:
            x,y=x.to(device),y.to(device); logits=model(x); loss=criterion(logits,y)
            loss_sum+=loss.item()*y.size(0); ys.extend(y.cpu().tolist()); ps.extend(logits.argmax(1).cpu().tolist())
    return loss_sum/len(loader.dataset), f1_score(ys,ps,average='macro'), balanced_accuracy_score(ys,ps), ys, ps

best=-1
for epoch in range(1,a.epochs+1):
    model.train(); running=0.0
    for x,y in train_loader:
        x,y=x.to(device),y.to(device); opt.zero_grad(set_to_none=True); logits=model(x); loss=criterion(logits,y); loss.backward(); opt.step(); running+=loss.item()*y.size(0)
    vl,vf1,vba,_,_=evaluate(val_loader)
    print(f'epoch={epoch} train_loss={running/len(train_ds):.4f} val_loss={vl:.4f} macro_f1={vf1:.4f} bal_acc={vba:.4f}')
    if vf1>best:
        best=vf1; torch.save({'model':model.state_dict(),'classes':train_ds.classes,'model_name':a.model},out/'best.pt')

ck=torch.load(out/'best.pt',map_location=device); model.load_state_dict(ck['model'])
tl,tf1,tba,ys,ps=evaluate(test_loader)
print('\nTEST',{'loss':tl,'macro_f1':tf1,'balanced_accuracy':tba})
print(classification_report(ys,ps,target_names=test_ds.classes,digits=4))
(Path(out)/'metrics.json').write_text(json.dumps({'test_loss':tl,'macro_f1':tf1,'balanced_accuracy':tba,'classes':test_ds.classes},indent=2))
