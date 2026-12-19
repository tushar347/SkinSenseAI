/**
 * The refresh-on-401 interceptor, driven against a stubbed `fetch`.
 *
 * This runs under plain Node with no test framework, because the frontend has
 * none and adding one for one module is a larger change than the thing it tests.
 * `lib/api.ts` is imported directly — Node strips the types — after stubbing the
 * two browser globals it touches.
 *
 * Run with `node scripts/test-api.mjs`. Exit code 0 means every case passed.
 *
 * What is worth checking here is not that a retry happens, but that it happens
 * **once**, **concurrently shared**, and **never on a path where a 401 means
 * something other than an expired session**.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

/** Minimal browser globals: `document.cookie` and `window.location`. */
const cookieJar = { value: "" };
globalThis.document = {
  get cookie() {
    return cookieJar.value;
  },
  set cookie(next) {
    cookieJar.value = next;
  },
};
globalThis.window = { location: { pathname: "/dashboard", href: "" } };

const { apiRequest, apiUpload, ApiError } = await import("../lib/api.ts");

let passed = 0;
const failures = [];

async function test(name, body) {
  try {
    await body();
    passed += 1;
  } catch (reason) {
    failures.push({ name, reason });
  }
}

/** A `fetch` stub that records calls and answers from a queue of responses. */
function stubFetch(handler) {
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), method: options.method ?? "GET", options });
    return handler(String(url), options, calls.length);
  };
  return calls;
}

function json(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

/* --- a 401 is retried once, after a refresh -------------------------------- */

await test("a 401 triggers exactly one refresh and one retry", async () => {
  let refreshes = 0;
  const calls = stubFetch((url, _options, n) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, { access_token: "a", refresh_token: "r" });
    }
    return n === 1 ? json(401, { error: { message: "expired" } }) : json(200, { ok: true });
  });

  const result = await apiRequest("/api/v1/skin/scans");
  assert.deepEqual(result, { ok: true });
  assert.equal(refreshes, 1, "expected one refresh");
  assert.equal(calls.length, 3, "expected original + refresh + retry");
});

await test("a retry that also answers 401 is not retried again", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    return json(401, { error: { message: "still gone" } });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/skin/scans"),
    (reason) => reason instanceof ApiError && reason.status === 401,
  );
  assert.equal(refreshes, 1, "must not refresh twice");
});

await test("a failed refresh surfaces the original 401 rather than throwing", async () => {
  stubFetch((url) =>
    url.endsWith("/api/v1/auth/refresh")
      ? json(401, { error: { message: "refresh dead" } })
      : json(401, { error: { message: "expired" } }),
  );

  await assert.rejects(
    () => apiRequest("/api/v1/skin/scans"),
    (reason) => reason instanceof ApiError && reason.status === 401,
  );
});

await test("a network error during refresh surfaces the original 401", async () => {
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) throw new Error("offline");
    return json(401, { error: { message: "expired" } });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/skin/scans"),
    (reason) => reason instanceof ApiError && reason.status === 401,
  );
});

/* --- concurrent 401s share one refresh -------------------------------------- */

await test("four concurrent 401s cause exactly one refresh", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    // Every original call 401s; every retry succeeds.
    return refreshes === 0
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  const results = await Promise.all([
    apiRequest("/api/v1/skin/scans"),
    apiRequest("/api/v1/auth/me"),
    apiRequest("/api/v1/consents"),
    apiRequest("/api/v1/marketplace/cart"),
  ]);

  assert.equal(refreshes, 1, "single-flight must collapse to one refresh");
  assert.equal(results.length, 4);
  for (const result of results) assert.deepEqual(result, { ok: true });
});

await test("a second refresh is allowed after the first has settled", async () => {
  // `inFlightRefresh` must be cleared once it settles, or a later expired session
  // would join a promise that has already resolved and never actually refresh.
  //
  // The stub keys off the count of *non-refresh* calls rather than the refresh
  // count: every original call 401s and every retry succeeds, so each request
  // needs its own refresh.
  let refreshes = 0;
  let originals = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    originals += 1;
    return originals % 2 === 1
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  await apiRequest("/api/v1/skin/scans");
  await apiRequest("/api/v1/skin/scans");
  assert.equal(refreshes, 2, "each expired session gets its own refresh");
});

/* --- a 401 that does not mean "session expired" ----------------------------- */

await test("a wrong password on account deletion never rotates the session", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    return json(401, { error: { message: "Password is incorrect" } });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/account", { method: "DELETE", body: "{}" }),
    (reason) => reason.status === 401,
  );
  assert.equal(refreshes, 0, "a mistyped password must not revoke the session");
});

await test("bad credentials on login never trigger a refresh", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) refreshes += 1;
    return json(401, { error: { message: "Invalid email or password" } });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/auth/login", { method: "POST", body: "{}" }),
    (reason) => reason.status === 401,
  );
  assert.equal(refreshes, 0);
});

await test("a dead refresh token does not recurse", async () => {
  // The property is that the interceptor does not call the refresh endpoint *in
  // response to* a 401 from the refresh endpoint. Counting refresh calls would be
  // wrong here: the request under test **is** a refresh call, so the count would
  // be 1 even with no retry. Total fetch calls is the honest measure — one means
  // the original was sent and nothing followed it.
  const calls = stubFetch(() => json(401, { error: { message: "expired" } }));

  await assert.rejects(() => apiRequest("/api/v1/auth/refresh", { method: "POST" }));
  assert.equal(calls.length, 1, "the refresh endpoint must not refresh itself");
});

await test("a bearer caller is never silently refreshed", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) refreshes += 1;
    return json(401, { error: { message: "expired" } });
  });

  await assert.rejects(
    () =>
      apiRequest("/api/v1/skin/scans", {
        headers: { Authorization: "Bearer some-token" },
      }),
    (reason) => reason.status === 401,
  );
  assert.equal(refreshes, 0, "the refresh cookie may belong to another identity");
});

await test("a query string does not defeat the path check", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) refreshes += 1;
    return json(401, { error: { message: "expired" } });
  });

  await assert.rejects(() =>
    apiRequest("/api/v1/account?confirm=true", { method: "DELETE", body: "{}" }),
  );
  assert.equal(refreshes, 0);
});

/**
 * Every path where a 401 means "the credential in the body was wrong" rather than
 * "the session expired". Retrying these revokes the caller's own session, and on
 * `/verification/confirm` it also spends a second of only five allowed guesses.
 *
 * The list mirrors `NO_REFRESH_PATHS` in `lib/api.ts`. It is written out here
 * rather than imported, because a test that reads the set it is checking cannot
 * notice an entry that was wrongly added or wrongly removed.
 */
const CREDENTIAL_401_PATHS = [
  "/api/v1/auth/login",
  "/api/v1/auth/login/2fa",
  "/api/v1/auth/refresh",
  "/api/v1/auth/logout",
  "/api/v1/auth/register",
  "/api/v1/auth/forgot-password",
  "/api/v1/auth/reset-password",
  "/api/v1/account",
  "/api/v1/two-factor/setup",
  "/api/v1/two-factor/confirm",
  "/api/v1/two-factor/disable",
  "/api/v1/two-factor/recovery-codes",
  "/api/v1/verification/confirm",
];

for (const path of CREDENTIAL_401_PATHS) {
  await test(`a 401 from ${path} never triggers a refresh`, async () => {
    // Counting refresh calls would be wrong for `/auth/refresh` itself: the
    // request under test *is* a refresh call, so the count would read 1 with no
    // retry at all. Total fetches is the honest measure — exactly one means the
    // original was sent and nothing followed it.
    const calls = stubFetch(() => json(401, { error: { message: "rejected" } }));

    await assert.rejects(
      () => apiRequest(path, { method: "POST", body: "{}" }),
      (reason) => reason.status === 401,
    );
    assert.equal(calls.length, 1, `${path} must not rotate the session or retry`);
  });
}

await test("an ordinary path still refreshes, so the list is not blanket", async () => {
  // The counterpart to the loop above: without this, emptying `NO_REFRESH_PATHS`
  // entirely would pass every case in it.
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    return refreshes === 0
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  await apiRequest("/api/v1/skin/scans");
  assert.equal(refreshes, 1);
});

/* --- non-401s are untouched ------------------------------------------------- */

await test("a 403 is not retried", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) refreshes += 1;
    return json(403, { error: { message: "forbidden" } });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/admin/summary"),
    (reason) => reason.status === 403,
  );
  assert.equal(refreshes, 0);
});

await test("a 409 keeps its details and is not retried", async () => {
  let refreshes = 0;
  stubFetch((url) => {
    if (url.endsWith("/api/v1/auth/refresh")) refreshes += 1;
    return json(409, {
      error: {
        message: "gone",
        details: { cart_item_ids: ["a"], product_ids: ["b"] },
      },
    });
  });

  await assert.rejects(
    () => apiRequest("/api/v1/marketplace/checkout", { method: "POST", body: "{}" }),
    (reason) => {
      assert.equal(reason.status, 409);
      assert.deepEqual(reason.details.cart_item_ids, ["a"]);
      return true;
    },
  );
  assert.equal(refreshes, 0);
});

/* --- the retry carries the rotated CSRF token ------------------------------- */

await test("the retry sends the CSRF token the refresh rotated to", async () => {
  cookieJar.value = "skinsense_csrf=old-token";
  const sent = [];
  stubFetch((url, options) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      // The server rotates the CSRF token on refresh.
      cookieJar.value = "skinsense_csrf=new-token";
      return json(200, {});
    }
    sent.push(options.headers?.["X-CSRF-Token"]);
    return sent.length === 1
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  await apiRequest("/api/v1/marketplace/checkout", { method: "POST", body: "{}" });
  assert.deepEqual(sent, ["old-token", "new-token"]);
  cookieJar.value = "";
});

await test("the retry does not duplicate a caller's own headers", async () => {
  const sent = [];
  stubFetch((url, options) => {
    if (url.endsWith("/api/v1/auth/refresh")) return json(200, {});
    sent.push(options.headers);
    return sent.length === 1
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  await apiRequest("/api/v1/thing", {
    method: "POST",
    headers: { "X-Trace": "abc" },
    body: "{}",
  });
  assert.equal(sent.length, 2);
  for (const headers of sent) {
    assert.equal(headers["X-Trace"], "abc");
    assert.equal(headers["Content-Type"], "application/json");
  }
});

/* --- uploads go through the same path --------------------------------------- */

await test("apiUpload retries once and does not set a multipart Content-Type", async () => {
  let refreshes = 0;
  const sent = [];
  stubFetch((url, options) => {
    if (url.endsWith("/api/v1/auth/refresh")) {
      refreshes += 1;
      return json(200, {});
    }
    sent.push(options.headers);
    return sent.length === 1
      ? json(401, { error: { message: "expired" } })
      : json(200, { ok: true });
  });

  const form = new FormData();
  form.append("file", "not-a-real-file");
  const result = await apiUpload("/api/v1/skin/scan", form);
  assert.deepEqual(result, { ok: true });
  assert.equal(refreshes, 1);
  // FormData must set its own boundary; a JSON Content-Type would break the upload.
  assert.equal(sent[0]["Content-Type"], undefined);
});

/* --- redirectToLogin is loop-safe ------------------------------------------- */

await test("redirectToLogin does nothing on the login page", async () => {
  globalThis.window.location.pathname = "/login";
  globalThis.window.location.href = "";
  const { redirectToLogin } = await import("../lib/api.ts");
  redirectToLogin();
  assert.equal(globalThis.window.location.href, "", "must not reload the login page");
  globalThis.window.location.pathname = "/dashboard";
});

await test("redirectToLogin navigates from anywhere else", async () => {
  globalThis.window.location.href = "";
  const { redirectToLogin } = await import("../lib/api.ts");
  redirectToLogin();
  assert.equal(globalThis.window.location.href, "/login");
});

/* --- which model-card line a scan may show --------------------------------- */

/**
 * `mock: false` does not mean a real model answered. A scan rejected by the
 * quality gate, or one answered while no approved model could serve, carries it
 * because nothing mock was involved — nothing ran at all. The report page used
 * to branch on the flag and printed "Approved model result." for both, which in
 * a production configuration is every scan, since `validate_runtime()` refuses
 * to start with `DEV_MOCK_AI=true` outside development.
 *
 * These cases run against the branch itself rather than a rendered page, because
 * this repository has no component test runner and a page's JSX cannot be
 * exercised by anything it runs.
 */
const { resultLineKey, showsNoModelBadge } = await import("../lib/resultSource.ts");

await test("a mock scan shows the mock line", () => {
  assert.equal(resultLineKey("mock"), "report.mockResult");
  assert.equal(showsNoModelBadge("mock"), false);
});

await test("a model scan shows the approved-model line", () => {
  assert.equal(resultLineKey("model"), "report.realResult");
  assert.equal(showsNoModelBadge("model"), false);
});

await test("a scan no model produced never shows the approved-model line", () => {
  assert.equal(resultLineKey("none"), "report.noModelRan");
  assert.equal(showsNoModelBadge("none"), true);
});

await test("an unrecognised source falls back to the honest line", () => {
  // A new source added on the server must never be presented as an
  // approved-model result by default — that is the failure this whole branch
  // exists to prevent.
  for (const value of ["", "MODEL", "modeled", "None", undefined, null, 0]) {
    assert.equal(
      resultLineKey(value),
      "report.noModelRan",
      `${String(value)} must not be presented as a real result`,
    );
    assert.equal(showsNoModelBadge(value), true);
  }
});

/* --- what the capture gate's issue codes tell the reader -------------------- */

/**
 * M3.1 asks for user-friendly fix hints. The report page printed the codes
 * themselves — `IMAGE_BLURRY, NOT_A_PHOTO` — which names the problem in a
 * machine's vocabulary and says nothing about what to do about it.
 *
 * The mapping is tested rather than the rendered card because this repository has
 * no component test runner; `scripts/test-api.mjs` imports plain modules under
 * Node and a page's JSX is unreachable from here.
 */
const { captureFixKey } = await import("../lib/captureHints.ts");

/**
 * Every code the gate can emit. Written out here rather than imported from
 * `captureHints.ts`, because a test that reads the set it is checking cannot
 * notice a code that was wrongly added or wrongly removed — and the server's set
 * is what has to be covered, not this file's own opinion of it.
 *
 * `tests/test_quality.py::test_every_issue_code_is_one_the_client_can_act_on`
 * pins the same six from the other side.
 */
const GATE_ISSUE_CODES = [
  "IMAGE_TOO_SMALL",
  "IMAGE_BLURRY",
  "IMAGE_TOO_DARK",
  "IMAGE_TOO_BRIGHT",
  "IMAGE_CLIPPED",
  "NOT_A_PHOTO",
];

for (const code of GATE_ISSUE_CODES) {
  await test(`${code} gets its own hint, not a generic one`, () => {
    const key = captureFixKey(code);
    assert.notEqual(
      key,
      "report.fixUnknown",
      `${code} must have a specific instruction`,
    );
    assert.ok(key.startsWith("report.fix"), key);
  });
}

await test("every gate code maps to a distinct hint", () => {
  // Six codes collapsing onto one key would leave a reader with the same
  // instruction for an out-of-focus photo and for a screenshot, which is the
  // failure the per-code hints exist to fix.
  const keys = GATE_ISSUE_CODES.map(captureFixKey);
  assert.equal(new Set(keys).size, GATE_ISSUE_CODES.length, `keys: ${keys}`);
});

await test("an unrecognised code falls back to the generic retake", () => {
  // A code added on the server later must not be given a meaning this file has
  // never seen: the failure that would cause is a hint that sounds authoritative
  // and describes something nobody measured.
  for (const value of ["", "IMAGE_BLURRY ", "image_blurry", "FACE_MISSING", undefined, null, 0]) {
    assert.equal(
      captureFixKey(value),
      "report.fixUnknown",
      `${String(value)} must not be given a specific hint`,
    );
  }
});

await test("an inherited Object.prototype key is not treated as a code", () => {
  // `FIX_KEYS` is a plain object, so indexing it without an own-property check
  // would resolve these to functions rather than to a dictionary key.
  for (const value of ["constructor", "toString", "valueOf", "hasOwnProperty", "__proto__"]) {
    assert.equal(
      captureFixKey(value),
      "report.fixUnknown",
      `${value} must not resolve through the prototype chain`,
    );
  }
});

await test("every hint key this module can return exists in both dictionaries", () => {
  // The gap the i18n guard cannot close. It verifies literal `t("section.key")`
  // calls, and these keys arrive through a function, so it never sees them — a
  // rename in `en.json` would pass the guard and print the raw key to a reader.
  // `CaptureFixKey` being derived from `en.json` makes a rename a type error,
  // but `node scripts/test-api.mjs` runs without a type checker, so the same
  // property is asserted here at runtime.
  const en = JSON.parse(readFileSync(new URL("../i18n/en.json", import.meta.url), "utf8"));
  const bn = JSON.parse(readFileSync(new URL("../i18n/bn.json", import.meta.url), "utf8"));

  const reachable = new Set([
    ...GATE_ISSUE_CODES.map(captureFixKey),
    captureFixKey("an unrecognised code"),
  ]);

  for (const key of reachable) {
    const [section, name] = key.split(".");
    for (const [label, dictionary] of [["en.json", en], ["bn.json", bn]]) {
      const text = dictionary[section]?.[name];
      assert.equal(
        typeof text,
        "string",
        `${label} has no text for ${key}, which captureFixKey can return`,
      );
      assert.notEqual(text.trim(), "", `${label}: ${key} is empty`);
    }
  }
});

/* --- what a skin-type answer is allowed to render --------------------------- */

/**
 * The second capability's version of the branch above, and it needs its own
 * module because it has a second rule the scan report does not: an abstention
 * must not render a class.
 *
 * These run against the branch rather than a rendered page for the same reason
 * the scan cases do — this repository has no component test runner, and
 * `scripts/test-api.mjs` cannot reach JSX.
 */
const { skinTypeLineKey, showsNoModelBadge: showsNoSkinTypeModelBadge, renderableSkinType } =
  await import("../lib/skinTypeResult.ts");

await test("a mock skin-type answer shows the mock line", () => {
  assert.equal(skinTypeLineKey("mock"), "skinType.mockResult");
  assert.equal(showsNoSkinTypeModelBadge("mock"), false);
});

await test("a model skin-type answer shows the approved-model line", () => {
  assert.equal(skinTypeLineKey("model"), "skinType.realResult");
  assert.equal(showsNoSkinTypeModelBadge("model"), false);
});

await test("a skin-type answer no model produced never shows the approved line", () => {
  assert.equal(skinTypeLineKey("none"), "skinType.noModelRan");
  assert.equal(showsNoSkinTypeModelBadge("none"), true);
});

await test("an unrecognised skin-type source falls back to the honest line", () => {
  for (const value of ["", "MODEL", "modeled", "None", undefined, null, 0]) {
    assert.equal(
      skinTypeLineKey(value),
      "skinType.noModelRan",
      `${String(value)} must not be presented as a real result`,
    );
    assert.equal(showsNoSkinTypeModelBadge(value), true);
  }
});

await test("only a SUCCESS may render a class", () => {
  for (const code of ["OILY", "DRY", "COMBINATION", "NORMAL"]) {
    assert.equal(renderableSkinType("SUCCESS", code), code);
  }
});

await test("an abstention renders no class even if one arrived", () => {
  // The abstention message tells the reader to answer the questionnaire. A label
  // beside that sentence would say the opposite, and `?? "Oily"` is the most
  // natural way for a page to introduce one.
  for (const status of [
    "UNCERTAIN",
    "MODEL_UNAVAILABLE",
    "PROCESSING_ERROR",
    "QUALITY_REJECTED",
  ]) {
    assert.equal(
      renderableSkinType(status, "OILY"),
      null,
      `${status} must not render a class`,
    );
  }
});

await test("SENSITIVE can never be rendered", () => {
  // Sensitivity is a history of reactions and a photograph shows none of it.
  // The server cannot emit the code; this refuses it anyway, so a future server
  // change cannot put the word on screen through this path.
  assert.equal(renderableSkinType("SUCCESS", "SENSITIVE"), null);
});

await test("an unrecognised or inherited code renders no class", () => {
  for (const value of [
    "",
    "oily",
    "Oily",
    "NORMAL ",
    "constructor",
    "toString",
    "__proto__",
    undefined,
    null,
    0,
  ]) {
    assert.equal(
      renderableSkinType("SUCCESS", value),
      null,
      `${String(value)} must not be rendered as a skin type`,
    );
  }
});

await test("every skin-type line key this module can return exists in both dictionaries", () => {
  // The gap the i18n guard cannot close: it verifies literal `t("section.key")`
  // calls, and these keys arrive through a function, so it never sees them.
  const en = JSON.parse(readFileSync(new URL("../i18n/en.json", import.meta.url), "utf8"));
  const bn = JSON.parse(readFileSync(new URL("../i18n/bn.json", import.meta.url), "utf8"));

  const reachable = new Set([
    skinTypeLineKey("model"),
    skinTypeLineKey("mock"),
    skinTypeLineKey("none"),
    skinTypeLineKey("an unrecognised source"),
  ]);

  for (const key of reachable) {
    const [section, name] = key.split(".");
    for (const [label, dictionary] of [["en.json", en], ["bn.json", bn]]) {
      const text = dictionary[section]?.[name];
      assert.equal(
        typeof text,
        "string",
        `${label} has no text for ${key}, which skinTypeLineKey can return`,
      );
      assert.notEqual(text.trim(), "", `${label}: ${key} is empty`);
    }
  }
});

await test("a badge never carries a sentence that would overflow a narrow phone", () => {
  // `.badge` sets `white-space: nowrap` in `app/styles.css`, so a badge holding a
  // sentence cannot wrap — it pushes past the viewport on a 360px screen. The
  // badge beside a skin-type answer is therefore a short label, and the full
  // sentence stays in the model card where it has room.
  //
  // Only the badge is checked, not every key: the bound is what `.badge`'s
  // `nowrap` can hold, and the other keys are body copy that wraps normally.
  const en = JSON.parse(readFileSync(new URL("../i18n/en.json", import.meta.url), "utf8"));
  const bn = JSON.parse(readFileSync(new URL("../i18n/bn.json", import.meta.url), "utf8"));

  for (const [label, dictionary] of [["en.json", en], ["bn.json", bn]]) {
    const text = dictionary.skinType?.noModelBadge;
    assert.equal(typeof text, "string", `${label} has no skinType.noModelBadge`);
    assert.ok(
      text.length <= 24,
      `${label}: skinType.noModelBadge is ${text.length} characters — a badge cannot wrap`,
    );
  }
  // The sentence is still there, so shortening the badge lost no information.
  for (const [label, dictionary] of [["en.json", en], ["bn.json", bn]]) {
    assert.ok(
      dictionary.skinType?.noModelRan?.length > 24,
      `${label}: the full sentence must stay in the model card`,
    );
  }
});

/* --- report ----------------------------------------------------------------- */

for (const { name, reason } of failures) {
  console.error(`FAIL  ${name}`);
  console.error(`      ${reason?.message ?? reason}`);
}
console.log(`${passed} passed, ${failures.length} failed`);
process.exit(failures.length === 0 ? 0 : 1);
