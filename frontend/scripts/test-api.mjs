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

/* --- report ----------------------------------------------------------------- */

for (const { name, reason } of failures) {
  console.error(`FAIL  ${name}`);
  console.error(`      ${reason?.message ?? reason}`);
}
console.log(`${passed} passed, ${failures.length} failed`);
process.exit(failures.length === 0 ? 0 : 1);
