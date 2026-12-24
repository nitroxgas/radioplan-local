import test from "node:test";
import assert from "node:assert/strict";
import {
  CANONICAL_RESOLUTIONS,
  clampResolution,
  deriveAuthCapabilities,
  isResolutionAllowed,
} from "./authHelpers.ts";

test("CANONICAL_RESOLUTIONS mantém ordem canônica das 5 resoluções", () => {
  assert.deepEqual(CANONICAL_RESOLUTIONS, ["rapida", "media", "alta", "ultra", "maxima"]);
});

test("isResolutionAllowed libera tudo quando maxUserResolution é null (admin/local)", () => {
  for (const r of CANONICAL_RESOLUTIONS) {
    assert.equal(isResolutionAllowed(r, null), true);
  }
  assert.equal(clampResolution("maxima", null), "maxima");
});

test("isResolutionAllowed e clampResolution respeitam teto dinâmico (B4)", () => {
  assert.equal(isResolutionAllowed("alta", "alta"), true);
  assert.equal(isResolutionAllowed("ultra", "alta"), false);
  assert.equal(isResolutionAllowed("maxima", "alta"), false);
  assert.equal(clampResolution("ultra", "alta"), "alta");
  assert.equal(clampResolution("alta", "media"), "media");
  assert.equal(clampResolution("rapida", "media"), "rapida");
});

test("deriveAuthCapabilities diferencia local vs multiuser (anon)", () => {
  const localCap = deriveAuthCapabilities({
    auth_mode: "local",
    needs_bootstrap: false,
    authenticated: true,
    user: null,
    max_user_resolution: null,
    pending_users_count: 0,
  });
  assert.equal(localCap.isMultiuser, false);
  assert.equal(localCap.isAdmin, true);
  assert.equal(localCap.maxUserResolution, null);

  const anonCap = deriveAuthCapabilities({
    auth_mode: "multiuser",
    needs_bootstrap: false,
    authenticated: false,
    user: null,
    max_user_resolution: "alta",
    pending_users_count: 0,
  });
  assert.equal(anonCap.isMultiuser, true);
  assert.equal(anonCap.authenticated, false);
  assert.equal(anonCap.isAdmin, false);
  assert.equal(anonCap.maxUserResolution, "alta");
});
