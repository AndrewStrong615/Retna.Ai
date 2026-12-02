"""
Small, hand-written building blocks for setting a screener up at a new clinic without grades,
shared by site_study.py (the measurements, E1-E4 of PREREG.md) and screen.py (the tool).

  - blend_batchnorm: "blended AdaBN" (method M2; Schneider et al. 2020): instead of replacing
    the EyePACS BatchNorm statistics by the clinic's, mix them, trusting the clinic more the
    more photos it gave. Protects a small or one-sided set-up batch (e.g. 5% sick) from
    pulling the statistics too far.
  - platt_fit / em_prevalence: estimate the share of sick eyes in a batch of UNGRADED photos
    from their scores (method M5; Saerens et al. 2002): turn scores into probabilities with a
    1-D logistic fit on EyePACS validation, then repeatedly re-weight them for a new prior.
  - rate_cutoff: method M4, refer the share of photos a clinic expects from its stated
    disease rate.
  - unsure_band / unsure_flags: the "unsure, refer" output: a band around the cutoff, sized on
    EyePACS validation, plus disagreement between the 8 TTA views.
  - conformal_cutoffs / tiers / tier_readouts: the "unsure, refer" output done with
    per-class (Mondrian) split conformal prediction: two cutoffs from EyePACS validation with a
    stated miss rate per class that does not depend on the clinic's disease rate.
  - fit_logistic / logistic_logit: a small ridge logistic regression (Newton's method), used
    by the quality gate's learned "can this photo be read?" score.
  - fit_class_clouds / class_distance: the "unfamiliar photo" distance measured to the nearest
    of several clouds (healthy, sick), so disease itself does not look unusual.
None of these reads a grade from the clinic.
"""

import copy

import numpy as np
import torch


# ---------------------------------------------------------------- M2: blended AdaBN

def blend_batchnorm(adapted, source, n_setup, prior_n):
    """
    Mix each BatchNorm layer's statistics: w * EyePACS + (1 - w) * clinic, with
    w = prior_n / (prior_n + n_setup). prior_n is "how many photos the EyePACS statistics are
    worth": with prior_n = 0 this is plain AdaBN, with a huge prior_n nothing changes.
    The variance is mixed the same way (Schneider et al. 2020 do the same).
    `adapted` must be a copy whose statistics were re-measured on the clinic's photos
    (external_test.adapt_batchnorm); it is changed in place and returned.
    """
    w = prior_n / (prior_n + n_setup)
    # NOTE: mixing every layer at once like this, after all layers were re-measured together,
    # is NOT what M2 uses any more (see blended_adabn below): each layer's clinic statistics
    # were measured with the layers before it FULLY adapted, so the blend is inconsistent.
    src = [m for m in source.modules() if isinstance(m, torch.nn.BatchNorm2d)]
    dst = [m for m in adapted.modules() if isinstance(m, torch.nn.BatchNorm2d)]
    with torch.no_grad():
        for s, d in zip(src, dst):
            d.running_mean.mul_(1 - w).add_(w * s.running_mean.to(d.running_mean.device))
            d.running_var.mul_(1 - w).add_(w * s.running_var.to(d.running_var.device))
    return adapted


def blended_adabn(model, batches, device, n_setup, prior_n):
    """
    M2, done layer by layer (fixes a pilot bug, 2026-12-01). The pilot re-measured all 20
    BatchNorm layers at once (plain AdaBN) and only then mixed each layer with EyePACS's
    statistics. But layer k's clinic statistics had been measured on the output of layers
    1..k-1 FULLY adapted, while at scoring time those layers are only partly adapted (blended).
    The mismatch piles up layer after layer, and the pilot's M2 referred more photos than both
    M0 and M1, which a true blend of the two should not do.

    Here every layer is measured on what it will really see:
      for each BatchNorm layer, in the network's order:
        1. measure its mean/variance on the set-up photos (cumulative average), with every
           EARLIER layer already holding its final blended statistics and every LATER layer
           still holding EyePACS's;
        2. blend: w * EyePACS + (1 - w) * clinic, w = prior_n / (prior_n + n_setup).
    Cost: one pass over the set-up photos per BatchNorm layer (20 for ResNet-18). Nothing is
    trained and no grade is read. With prior_n = 0 this is AdaBN measured layer by layer (close
    to, but not bit-equal to, external_test.adapt_batchnorm, which measures every layer in one
    pass while normalizing each batch with that batch's own statistics); with a huge prior_n
    the model is unchanged.
    `batches` is a list of input tensors (the set-up photos, already normalized).
    """
    w = prior_n / (prior_n + n_setup)
    adapted = copy.deepcopy(model).eval()
    bns = [m for m in adapted.modules() if isinstance(m, torch.nn.BatchNorm2d)]

    class _Measured(Exception):
        """Raised right after the measuring layer ran: the rest of the network is not needed,
        which roughly halves the cost of the 20 passes."""

    def stop(module, inputs, output):
        raise _Measured

    with torch.no_grad():
        for bn in bns:
            src_mean, src_var = bn.running_mean.clone(), bn.running_var.clone()
            bn.reset_running_stats()
            bn.momentum = None                  # cumulative average over the set-up photos
            bn.train()                          # only THIS layer measures; all others are in eval mode
            hook = bn.register_forward_hook(stop)
            for x in batches:
                try:
                    adapted(x.to(device))
                except _Measured:
                    pass
            hook.remove()
            bn.eval()
            bn.running_mean.mul_(1 - w).add_(w * src_mean)
            bn.running_var.mul_(1 - w).add_(w * src_var)
    return adapted


# ---------------------------------------------------------------- M5: how many are sick?

def platt_fit(score, sick, iters=50):
    """
    P(sick | score) = sigmoid(a * score + b), fitted by Newton's method on EyePACS validation
    (a 2-number logistic regression, written out). Returns (a, b).
    """
    x = np.asarray(score, dtype=np.float64)
    y = np.asarray(sick, dtype=np.float64)
    X = np.stack([x, np.ones_like(x)], axis=1)
    w = np.zeros(2)
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(X @ w)))
        grad = X.T @ (p - y)
        hess = X.T @ (X * (p * (1 - p))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-10:
            break
    return float(w[0]), float(w[1])


def em_prevalence(score, platt, train_prior, iters=200, tol=1e-8):
    """
    Saerens et al. (2002): the calibrated probability p_i assumes the training share of sick
    eyes (train_prior). If the batch has share q instead, each eye's probability becomes
        p_i' = q p_i / pi0 / (q p_i / pi0 + (1 - q)(1 - p_i) / (1 - pi0)),
    and q itself must equal the mean of the p_i'. Start at pi0 and repeat until it settles.
    Returns the estimated share of sick photos in the batch.

    The scores MUST come from the same network the Platt fit was made on (the UNADAPTED
    model, EyePACS statistics). The pilot fed it scores after AdaBN; AdaBN re-centres every
    batch on itself, so the batch always looks "average" and the estimate sat near one value
    (~60%) whatever the true rate. Scores of the unadapted model still carry the camera
    shift (a new camera pushes them up, so the estimate runs high): that is the honest
    weakness of this method, and what the study measures.
    """
    a, b = platt
    p = 1 / (1 + np.exp(-(a * np.asarray(score, dtype=np.float64) + b)))
    q = train_prior
    for _ in range(iters):
        num = q * p / train_prior
        den = num + (1 - q) * (1 - p) / (1 - train_prior)
        q_new = float(np.mean(num / den))
        if abs(q_new - q) < tol:
            return q_new
        q = q_new
    return q


# ---------------------------------------------------------------- M4: refer the expected share

def rate_cutoff(setup_scores, stated_rate, ref_spec, target_sensitivity=0.90):
    """
    A clinic says "about stated_rate of our patients are sick". At the EyePACS operating point
    (target_sensitivity, ref_spec) it should then refer
        share = target_sensitivity * r + (1 - ref_spec) * (1 - r)
    of its photos. The cutoff is the score above which that share of the (ungraded) set-up
    photos lies.
    """
    r = float(np.clip(stated_rate, 0.0, 1.0))
    share = target_sensitivity * r + (1 - ref_spec) * (1 - r)
    return float(np.quantile(np.asarray(setup_scores, dtype=np.float64), 1 - share))


# ---------------------------------------------------------------- "unsure, refer"

def unsure_band(ref_scores, cut, share=0.10):
    """Half-width of the band around the cutoff that holds `share` of the reference
    (EyePACS validation) eyes: the closest `share` of eyes to the cutoff are "unsure"."""
    return float(np.quantile(np.abs(np.asarray(ref_scores, dtype=np.float64) - cut), share))


def unsure_flags(score, cut, band, view_scores=None):
    """
    Unsure = the score sits within `band` of the cutoff, OR (when the 8 TTA views are given,
    shape (n_views, n_eyes)) the views disagree on which side of the cutoff the eye falls.
    """
    flag = np.abs(np.asarray(score) - cut) < band
    if view_scores is not None:
        sides = np.asarray(view_scores) >= cut
        flag |= sides.any(axis=0) & ~sides.all(axis=0)
    return flag


def unsure_readouts(sick, score, cut, flag):
    """How the unsure flag behaves on graded photos (H6): error rates inside and outside the
    flagged group, and sensitivity / specificity when unsure counts as refer."""
    sick = np.asarray(sick, dtype=bool)
    referred = np.asarray(score) >= cut
    wrong = referred != sick
    inside, outside = flag, ~flag
    refer2 = referred | flag
    return {"unsure_share": float(flag.mean()),
            "error_in_unsure": float(wrong[inside].mean()) if inside.any() else float("nan"),
            "error_outside": float(wrong[outside].mean()) if outside.any() else float("nan"),
            "sens_unsure_refer": float(refer2[sick].mean()) if sick.any() else float("nan"),
            "spec_unsure_refer": float((~refer2[~sick]).mean()) if (~sick).any() else float("nan")}


# ---------------------------------------------------------------- "unsure, refer", conformal version

def conformal_cutoffs(ref_scores, ref_sick, alpha_sick=0.05, alpha_healthy=0.05):
    """
    Two cutoffs from graded REFERENCE eyes (EyePACS validation), one per class (Mondrian split
    conformal prediction; Vovk et al. 2005, Angelopoulos & Bates 2021 for a gentle introduction).

    For each new eye the screener keeps a SET of plausible answers:
      "sick"    is plausible if score >= t_sick,    t_sick    = a low score among the sick eyes;
      "healthy" is plausible if score <= t_healthy, t_healthy = a high score among the healthy eyes.
    t_sick is the k-th lowest sick reference score with k = floor(alpha_sick * (n_sick + 1)). If
    the reference eyes and a new sick eye are exchangeable (same camera, same disease mix WITHIN
    the sick class), the new eye's score falls below the k-th lowest of n reference scores with
    probability k / (n + 1) <= alpha_sick. So at most alpha_sick of sick eyes are ever told
    "clear" (only "healthy" plausible). The same holds for healthy eyes and "refer".

    Why per class: the promise is about sick eyes alone and healthy eyes alone, so it does NOT
    depend on how many of a clinic's patients are sick (5% or 60%). A single cutoff for 90%
    sensitivity keeps its sensitivity at any rate too, but says nothing about which eyes are
    borderline; this rule gives the borderline zone a size that follows from two stated error
    rates instead of a hand-picked band width. A new CAMERA breaks the exchangeability (scores
    move); that is what AdaBN is for, and what the clinic studies measure.

    Returns (t_sick, t_healthy). k = 0 means the class is always plausible (cutoff -inf / +inf).
    """
    s = np.asarray(ref_scores, dtype=np.float64)
    y = np.asarray(ref_sick, dtype=bool)
    sick_sorted = np.sort(s[y])                               # ascending
    healthy_sorted = np.sort(s[~y])[::-1]                     # descending
    k_s = int(np.floor(alpha_sick * (len(sick_sorted) + 1)))
    k_h = int(np.floor(alpha_healthy * (len(healthy_sorted) + 1)))
    t_sick = float(sick_sorted[k_s - 1]) if k_s >= 1 else -np.inf
    t_healthy = float(healthy_sorted[k_h - 1]) if k_h >= 1 else np.inf
    return t_sick, t_healthy


def tiers(score, t_sick, t_healthy):
    """
    Each eye's answer from its set of plausible classes:
      only "healthy" plausible  (score < t_sick and score <= t_healthy)  -> "clear"
      only "sick" plausible     (score >= t_sick and score > t_healthy)  -> "refer"
      both plausible, or neither (an eye between the two classes' usual scores) -> "unsure"
    "unsure" goes to a person (a grader), so in the screener it is "unsure, refer".
    """
    s = np.asarray(score, dtype=np.float64)
    sick_ok, healthy_ok = s >= t_sick, s <= t_healthy
    return np.where(healthy_ok & ~sick_ok, "clear", np.where(sick_ok & ~healthy_ok, "refer", "unsure"))


def tier_readouts(sick, tier):
    """
    How the three answers behave on graded photos:
      missed      share of sick photos told "clear" (the promise: <= alpha_sick);
      sens_any    1 - missed: sick photos that reach a person (unsure or refer);
      healthy_referred  share of healthy photos told "refer" outright (promise: <= alpha_healthy);
      cleared     share of ALL photos told "clear" (the workload the screener removes);
      unsure      share of all photos sent to a grader as unsure;
      spec_clear  share of healthy photos told "clear";
      sick_in_unsure  share of the unsure photos that are sick.
    """
    sick = np.asarray(sick, dtype=bool)
    tier = np.asarray(tier)
    clear, unsure, refer = tier == "clear", tier == "unsure", tier == "refer"
    nan = float("nan")
    return {"missed": float(clear[sick].mean()) if sick.any() else nan,
            "sens_any": float((~clear[sick]).mean()) if sick.any() else nan,
            "healthy_referred": float(refer[~sick].mean()) if (~sick).any() else nan,
            "spec_clear": float(clear[~sick].mean()) if (~sick).any() else nan,
            "cleared": float(clear.mean()), "unsure": float(unsure.mean()), "refer_share": float(refer.mean()),
            "sick_in_unsure": float(sick[unsure].mean()) if unsure.any() else nan}


# ---------------------------------------------------------------- quality gate building blocks

def fit_logistic(X, y, l2=1.0, iters=100, sample_weight=None):
    """
    Ridge logistic regression, written out: P(y = 1 | x) = sigmoid(w . z + b) with
    z = (x - mu) / sd (each input column standardized on the fitting photos). Fitted by Newton's
    method on   sum_i weight_i * logloss_i + l2/2 * |w|^2   (b is not penalized).
    With 512 features and a few thousand photos, l2 keeps the weights from chasing noise.
    Returns a dict {w, b, mu, sd} (numpy), read by logistic_logit.
    """
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    sw = np.ones(len(y)) if sample_weight is None else np.asarray(sample_weight, dtype=np.float64)
    mu, sd = X.mean(axis=0), X.std(axis=0) + 1e-8
    Z = np.hstack([(X - mu) / sd, np.ones((len(X), 1))])        # last column: the intercept
    w = np.zeros(Z.shape[1])
    pen = np.full(Z.shape[1], float(l2))
    pen[-1] = 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
        grad = Z.T @ (sw * (p - y)) + pen * w
        hess = (Z * (sw * p * (1 - p))[:, None]).T @ Z + np.diag(pen) + 1e-9 * np.eye(len(w))
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return {"w": w[:-1], "b": float(w[-1]), "mu": mu, "sd": sd}


def logistic_logit(X, fit):
    """The fitted model's logit w . z + b for each row of X (higher = more likely y = 1)."""
    Z = (np.asarray(X, dtype=np.float64) - fit["mu"]) / fit["sd"]
    return Z @ fit["w"] + fit["b"]


def fit_class_clouds(f, group, shrink=0.1):
    """
    "Unfamiliar photo" reference that does not treat disease as unusual (Lee et al. 2018 use
    exactly this form: one centre per class, one shared covariance).
    The single cloud of quality_check.fit_cloud is centred on the AVERAGE training photo; most
    training photos are healthy, so a photo full of lesions lands far out and gets flagged as
    "not a photo I know" (the pilot's gate sent many sick photos to cannot_read). Here every
    group (e.g. not referable / referable) gets its own centre, the spread around the centres is
    pooled into one covariance (shrunk toward a sphere like fit_cloud), and a photo's distance is
    to its NEAREST centre (class_distance).
    Returns (means: (k, d), precision: (d, d)).
    """
    f = np.asarray(f, dtype=np.float64)
    group = np.asarray(group)
    labels = sorted(set(group.tolist()))
    means = np.stack([f[group == g].mean(axis=0) for g in labels])
    centred = np.concatenate([f[group == g] - means[i] for i, g in enumerate(labels)])
    cov = centred.T @ centred / max(len(f) - len(labels), 1)
    target = np.eye(f.shape[1]) * np.trace(cov) / f.shape[1]
    return means, np.linalg.inv((1 - shrink) * cov + shrink * target)


def class_distance(f, means, precision):
    """Mahalanobis distance from each photo to the nearest of the group centres."""
    f = np.asarray(f, dtype=np.float64)
    d2 = np.stack([np.einsum("ij,jk,ik->i", f - m, precision, f - m) for m in np.asarray(means)], axis=1)
    return np.sqrt(d2.min(axis=1).clip(min=0))


def _checks():
    """CPU checks (run by selftest.py)."""
    rng = np.random.default_rng(0)
    out = {}
    # Platt + EM recover a known prior from scores drawn as the model would give them.
    s_h, s_s = rng.normal(-1.5, 1, 20000), rng.normal(2, 1, 5000)
    score = np.concatenate([s_h, s_s])
    sick = np.r_[np.zeros(len(s_h)), np.ones(len(s_s))]
    platt = platt_fit(score, sick)
    batch = np.concatenate([rng.normal(-1.5, 1, 1900), rng.normal(2, 1, 100)])     # 5% sick
    out["EM recovers a 5% disease rate (+-2 points) from ungraded scores"] = abs(em_prevalence(batch, platt, 0.2) - 0.05) < 0.02
    # rate_cutoff refers the expected share.
    cut = rate_cutoff(batch, 0.05, ref_spec=0.8)
    out["rate cutoff refers 0.9 r + 0.2 (1 - r) of the photos"] = abs((batch >= cut).mean() - (0.9 * .05 + .2 * .95)) < 0.002
    # unsure band holds the stated share of reference eyes.
    band = unsure_band(score, 0.5, 0.10)
    out["unsure band holds 10% of reference eyes"] = abs(unsure_flags(score, 0.5, band).mean() - 0.10) < 0.002
    views = np.stack([score + rng.normal(0, 0.3, len(score)) for _ in range(8)])
    out["view disagreement only adds unsure eyes"] = (unsure_flags(score, 0.5, band, views) >= unsure_flags(score, 0.5, band)).all()
    # blended BatchNorm: w = 0 -> clinic stats, huge prior -> EyePACS stats.
    a, b = torch.nn.BatchNorm2d(3), torch.nn.BatchNorm2d(3)
    a.running_mean.fill_(1.0); b.running_mean.fill_(3.0)
    m_src, m_ad = torch.nn.Sequential(a), torch.nn.Sequential(b)
    blend_batchnorm(m_ad, m_src, n_setup=100, prior_n=100)
    out["blended BatchNorm with prior = N sits halfway"] = torch.allclose(b.running_mean, torch.full((3,), 2.0))
    # Sequential blended AdaBN: huge prior = unchanged model; prior 0 = AdaBN (layer by layer).
    torch.manual_seed(0)
    net = torch.nn.Sequential(torch.nn.Conv2d(3, 4, 3), torch.nn.BatchNorm2d(4), torch.nn.ReLU(),
                              torch.nn.Conv2d(4, 4, 3), torch.nn.BatchNorm2d(4)).eval()
    xs = [torch.randn(16, 3, 12, 12) * 2 + 1 for _ in range(4)]
    same = blended_adabn(net, xs, torch.device("cpu"), n_setup=64, prior_n=1e12)
    out["blended AdaBN with a huge prior leaves the model unchanged"] = all(
        torch.allclose(v, same.state_dict()[k]) for k, v in net.state_dict().items()
        if not k.endswith("num_batches_tracked"))
    full = blended_adabn(net, xs, torch.device("cpu"), n_setup=64, prior_n=0)
    h = torch.cat([full(x) for x in xs])
    out["blended AdaBN with prior 0 centres the last layer on the set-up photos"] = (
        h.mean(dim=(0, 2, 3)) - full[4].bias).abs().max() < 1e-4
    half = blended_adabn(net, xs, torch.device("cpu"), n_setup=64, prior_n=64)
    out["blended AdaBN: the first layer's blend sits halfway (nothing before it changed)"] = torch.allclose(
        half[1].running_mean, (net[1].running_mean + full[1].running_mean) / 2, atol=1e-5)
    # Conformal tiers: on fresh draws from the same two score distributions, at most alpha of
    # each class is told the wrong sure answer, at ANY disease rate.
    t_s, t_h = conformal_cutoffs(score, sick, 0.05, 0.05)
    for rate in (0.05, 0.5):
        n_s = int(20000 * rate)
        new = np.concatenate([rng.normal(-1.5, 1, 20000 - n_s), rng.normal(2, 1, n_s)])
        new_sick = np.r_[np.zeros(20000 - n_s, bool), np.ones(n_s, bool)]
        r = tier_readouts(new_sick, tiers(new, t_s, t_h))
        out[f"conformal tiers miss <= 5% (+1 point) of sick eyes at {rate:.0%} sick"] = r["missed"] <= 0.06
        out[f"conformal tiers refer <= 5% (+1 point) of healthy eyes at {rate:.0%} sick"] = r["healthy_referred"] <= 0.06
    k = int(np.floor(0.05 * (5000 + 1)))
    out["conformal sick cutoff is the k-th lowest sick score"] = t_s == np.sort(s_s)[k - 1]
    out["tiers: clear < t_sick, refer > t_healthy"] = list(tiers(np.array([-9.0, 9.0]), t_s, t_h)) == ["clear", "refer"]
    # Ridge logistic regression finds a planted direction.
    X = rng.normal(0, 1, (3000, 5))
    y = (X[:, 1] - X[:, 3] + rng.normal(0, 0.5, 3000)) > 0
    fit = fit_logistic(X, y, l2=1.0)
    out["logistic regression: planted features get the big weights"] = (
        set(np.argsort(-np.abs(fit["w"]))[:2].tolist()) == {1, 3} and fit["w"][1] > 0 > fit["w"][3])
    # Class clouds: a far-out "sick" group is not unusual once it has its own centre.
    h = rng.normal(0, 1, (2000, 8))
    s_far = rng.normal(0, 1, (500, 8)) + 6.0
    g = np.r_[np.zeros(2000), np.ones(500)]
    means, prec = fit_class_clouds(np.vstack([h, s_far]), g)
    new_sick = rng.normal(0, 1, (200, 8)) + 6.0
    allf = np.vstack([h, s_far])
    one_mean = allf.mean(axis=0, keepdims=True)
    one_prec = np.linalg.inv(np.cov(allf.T) * 0.9 + 0.1 * np.eye(8) * np.trace(np.cov(allf.T)) / 8)
    out["class clouds: sick photos near their own centre (closer than to one shared cloud)"] = (
        class_distance(new_sick, means, prec).mean() < 4.0
        and class_distance(new_sick, means, prec).mean() < class_distance(new_sick, one_mean, one_prec).mean())
    out["class clouds: a photo far from both centres is still far"] = class_distance(
        np.full((1, 8), -10.0), means, prec)[0] > 10.0
    return out


if __name__ == "__main__":
    for name, ok in _checks().items():
        print("PASS " if ok else "FAIL ", name)
