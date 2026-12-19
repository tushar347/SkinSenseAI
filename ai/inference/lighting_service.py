"""Which lighting source answers, and why there is nothing to resolve.

The other three capabilities in this package resolve a model through the
registry, refuse an artifact that cannot serve, and answer `unavailable` rather
than falling back to a development mock. **None of that applies here**, and
saying so is the point of this module rather than an omission in it:

* **There is no artifact.** `ai/inference/lighting.py` computes two statistics
  from the pixels. Nothing is loaded, so nothing can be missing, unreadable or
  unevaluated.
* **There is no registry row and no model name.** A capability with no artifact
  has nothing to register, and `activate_model` retiring same-named rows would
  be retiring nothing.
* **There is no environment-variable path.** The other capabilities have none
  either, for the same reason: an undeclared way to put an artifact into
  service. Here there is no artifact to point at.
* **There is no mock.** A mock exists to stand in for a model that cannot serve.
  The measurement itself runs, so a mock would replace a real answer with a
  fake one — the exact substitution the other three capabilities refuse.

So this module is deliberately the smallest service in the package: one function
that delegates, and a docstring recording why the four resolution steps the
others need are absent. It exists rather than being skipped so that the endpoint
and any future evaluation harness read one implementation of "estimate lighting",
and so that adding a learned lighting model later has an obvious place to put
its resolution — rather than being bolted onto the route.

## The one thing this module must never become

A route to a **skin-tone** estimate. `ai/inference/lighting.py` measures why a
photograph cannot support one: a one-stop exposure shift changes the ITA band for
75.6% of real images, grey-world correction raises that to 88.6%, and
between-image ITA variation is only 1.40× within-image variation. A model that
inferred tone and were registered under this capability's name would turn a
`per_lighting` fairness breakdown into a skin-tone breakdown with a different
label, which is worse than having no breakdown at all.
"""

from __future__ import annotations

from ai.inference.lighting import LightingResult, estimate_lighting

# What this capability would register under if it ever had an artifact. It is
# **not** used for a registry lookup, because there is nothing to look up, and
# it is not a name the model registry knows. It exists so that a future learned
# lighting model cannot be registered under the skin-type or concern names by
# accident, and so a reader can tell at a glance which capability this is.
CAPABILITY_NAME = "Lighting estimator"


def measure_lighting(image_bytes: bytes) -> LightingResult:
    """Measure one photograph's lighting.

    Delegates rather than wrapping in a cache: there is no artifact identity to
    key a cache on, and the statistics are cheap enough that caching them would
    buy nothing while adding a way for a stale entry to outlive a code change.
    """
    return estimate_lighting(image_bytes)


__all__ = ["CAPABILITY_NAME", "measure_lighting"]
