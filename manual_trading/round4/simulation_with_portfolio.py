"""
AETHER_CRYSTAL Portfolio PnL Simulator
"""

import numpy as np
import matplotlib.pyplot as plt

# ─── CONSTANTS ─────────────────────────────────────────────────────────────
S0    = 50.0
SIGMA = 2.51
R     = 0.0
TRADING_DAYS_PER_YEAR = 252
STEPS_PER_DAY         = 4

def weeks_to_years(w): return (w * 5) / TRADING_DAYS_PER_YEAR
def steps_for_weeks(w): return int(round(w * 5 * STEPS_PER_DAY))


# ─── PORTFOLIO DEFINITION ──────────────────────────────────────────────────
# position:      positive = long, negative = short
# price_paid:    ASK if buying, BID if selling
# binary_payout: payout if binary put expires ITM (default 10)
# ko_barrier:    knockout level for KO put (default 35)

portfolio = [
    # Underlying
    {"product": "AC",        "position":   15,  "price_paid": 50.025},

    # 3-week vanilla
    # {"product": "AC_50_P",   "position":  50,  "price_paid": 12.05},
    # {"product": "AC_50_C",   "position": -50,  "price_paid": 12.0},
    # {"product": "AC_35_P",   "position":  50,  "price_paid": 4.35},
    # {"product": "AC_40_P",   "position":  50,  "price_paid": 6.55},
    # {"product": "AC_45_P",   "position":  50,  "price_paid": 9.1},
    {"product": "AC_60_C",   "position": -50,  "price_paid": 8.8},

    # 2-week vanilla
    {"product": "AC_50_P_2", "position":  50,  "price_paid": 9.75},
    {"product": "AC_50_C_2", "position":  50,  "price_paid": 9.75},

    # Exotics
    {"product": "AC_50_CO",  "position": -50,  "price_paid": 22.2},
    {"product": "AC_40_BP",  "position": -50,  "price_paid": 5.0,   "binary_payout": 10.0},
    {"product": "AC_45_KO",  "position": 500,  "price_paid": 0.175, "ko_barrier": 35.0},
]

# ─── SIMULATION PARAMETERS ────────────────────────────────────────────────
N_SIMS = 100    # sims per batch (matches the competition)
N_RUNS = 500    # number of batches


# ─── PATH GENERATION ───────────────────────────────────────────────────────
# Contract multiplier: each contract = 3000 underlying units
MULT = 3000

# Step indices for reading off the single shared path
STEPS_2WK = steps_for_weeks(2)   # index of end-of-week-2 observation
STEPS_3WK = steps_for_weeks(3)   # index of end-of-week-3 (final)

def simulate_paths(n_sims):
    """Simulate ONE 3-week path per sim. All products read from this same path."""
    n_steps = STEPS_3WK
    years   = weeks_to_years(3)
    dt      = years / n_steps
    Z       = np.random.standard_normal((n_sims, n_steps))
    log_ret = (R - 0.5 * SIGMA**2) * dt + SIGMA * np.sqrt(dt) * Z
    paths   = np.empty((n_sims, n_steps + 1))
    paths[:, 0]  = S0
    paths[:, 1:] = S0 * np.exp(np.cumsum(log_ret, axis=1))
    return paths


# ─── PAYOFF FUNCTIONS ──────────────────────────────────────────────────────
def compute_payoff(product, paths):
    """
    All products read from the same shared 3-week path.
    2-week products observe paths[:, STEPS_2WK] as their terminal price.
    KO put checks the barrier across the full path.
    """
    name = product["product"]
    S_2wk = paths[:, STEPS_2WK]   # price at end of week 2
    S_3wk = paths[:, -1]          # price at end of week 3

    if name == "AC":
        return S_3wk
    elif name == "AC_50_C":
        return np.maximum(S_3wk - 50, 0)
    elif name == "AC_50_P":
        return np.maximum(50 - S_3wk, 0)
    elif name == "AC_35_P":
        return np.maximum(35 - S_3wk, 0)
    elif name == "AC_40_P":
        return np.maximum(40 - S_3wk, 0)
    elif name == "AC_45_P":
        return np.maximum(45 - S_3wk, 0)
    elif name == "AC_60_C":
        return np.maximum(S_3wk - 60, 0)
    elif name == "AC_50_P_2":
        return np.maximum(50 - S_2wk, 0)   # observes same path at 2wk mark
    elif name == "AC_50_C_2":
        return np.maximum(S_2wk - 50, 0)   # observes same path at 2wk mark
    elif name == "AC_50_CO":
        # At 2wk mark holder picks call or put; settles at 3wk — all same path
        return np.where(S_2wk >= 50,
                        np.maximum(S_3wk - 50, 0),
                        np.maximum(50 - S_3wk, 0))
    elif name == "AC_40_BP":
        payout = product.get("binary_payout", 10.0)
        return np.where(S_3wk < 40, payout, 0.0)
    elif name == "AC_45_KO":
        barrier = product.get("ko_barrier", 35.0)
        knocked = np.any(paths <= barrier, axis=1)   # checks entire path
        return np.where(knocked, 0.0, np.maximum(45 - S_3wk, 0))
    else:
        raise ValueError(f"Unknown product: {name}")


# ─── PRINT POSITIONS ───────────────────────────────────────────────────────
print("=" * 50)
print("  CURRENT POSITIONS")
print("=" * 50)
print(f"  {'Product':<14} {'Position':>9} {'Price Paid':>11}")
print("  " + "-" * 36)
for p in portfolio:
    side = "LONG" if p["position"] > 0 else "SHORT"
    print(f"  {p['product']:<14} {side+' '+str(abs(p['position'])):>9} {p['price_paid']:>11.4f}")
print("=" * 50)
print()


# ─── RUN SIMULATION ────────────────────────────────────────────────────────
def portfolio_pnl(portfolio, n_sims):
    paths = simulate_paths(n_sims)      # single shared path for all products
    total = np.zeros(n_sims)
    for p in portfolio:
        raw    = compute_payoff(p, paths)
        total += p["position"] * (raw - p["price_paid"])
    return total * MULT                 # scale to XIRECs per contract

all_pnls    = []
batch_means = []

print(f"Running {N_RUNS} batches of {N_SIMS} sims...")
for _ in range(N_RUNS):
    pnls = portfolio_pnl(portfolio, N_SIMS)
    all_pnls.extend(pnls)
    batch_means.append(np.mean(pnls))

all_pnls    = np.array(all_pnls)
batch_means = np.array(batch_means)


# ─── PRINT RESULTS ─────────────────────────────────────────────────────────
print()
print("=" * 55)
print("  PORTFOLIO PnL SUMMARY  (XIRECs, multiplier=3000)")
print("=" * 55)
print(f"  Batches x sims/batch : {N_RUNS} x {N_SIMS}")
print(f"  Total simulations    : {N_RUNS * N_SIMS:,}")
print()
print("  Per-simulation PnL:")
print(f"    Mean               : {np.mean(all_pnls):>8.4f}")
print(f"    Std dev            : {np.std(all_pnls):>8.4f}")
print(f"    5th  pct           : {np.percentile(all_pnls,  5):>8.4f}")
print(f"    95th pct           : {np.percentile(all_pnls, 95):>8.4f}")
print(f"    % profitable       : {np.mean(all_pnls > 0)*100:>7.1f}%")
print()
print("  Batch-mean PnL (what the scorer sees per 100-sim round):")
print(f"    Mean of means      : {np.mean(batch_means):>8.4f}")
print(f"    Std of means       : {np.std(batch_means):>8.4f}")
print(f"    5th  pct           : {np.percentile(batch_means,  5):>8.4f}")
print(f"    95th pct           : {np.percentile(batch_means, 95):>8.4f}")
print(f"    % batches positive : {np.mean(batch_means > 0)*100:>7.1f}%")
print("=" * 55)


# ─── PLOTS ─────────────────────────────────────────────────────────────────
plt.style.use("dark_background")
BG, PANEL, GRID = "#0D1117", "#161B22", "#21262D"
TEXT, GREEN, RED = "#E6EDF3", "#3FB950", "#F85149"

fig, axes = plt.subplots(1, 3, figsize=(16, 5), facecolor=BG)

ax = axes[0]
ax.set_facecolor(PANEL)
ax.hist(all_pnls, bins=100, color=GREEN if np.mean(all_pnls) >= 0 else RED,
        alpha=0.75, edgecolor="none", density=True)
ax.axvline(0,                           color=TEXT,  lw=1.2, ls=":")
ax.axvline(np.mean(all_pnls),           color=GREEN, lw=1.5, label=f"Mean={np.mean(all_pnls):.2f}")
ax.axvline(np.percentile(all_pnls,  5), color=RED,   lw=1,   ls="--", label="5th/95th pct")
ax.axvline(np.percentile(all_pnls, 95), color=RED,   lw=1,   ls="--")
ax.set_title("Per-Simulation PnL", color=TEXT, fontweight="bold")
ax.set_xlabel("PnL", color=TEXT); ax.set_ylabel("Density", color=TEXT)
ax.legend(fontsize=8, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT)
ax.grid(color=GRID, lw=0.4); ax.tick_params(colors=TEXT)
for s in ax.spines.values(): s.set_color(GRID)

ax = axes[1]
ax.set_facecolor(PANEL)
ax.hist(batch_means, bins=60, color="#58A6FF", alpha=0.75, edgecolor="none", density=True)
ax.axvline(0,                              color=TEXT,  lw=1.2, ls=":")
ax.axvline(np.mean(batch_means),           color=GREEN, lw=1.5, label=f"Mean={np.mean(batch_means):.2f}")
ax.axvline(np.percentile(batch_means,  5), color=RED,   lw=1,   ls="--", label="5th/95th pct")
ax.axvline(np.percentile(batch_means, 95), color=RED,   lw=1,   ls="--")
ax.set_title(f"Batch-Mean PnL ({N_SIMS} sims/batch)", color=TEXT, fontweight="bold")
ax.set_xlabel("Mean PnL", color=TEXT); ax.set_ylabel("Density", color=TEXT)
ax.legend(fontsize=8, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT)
ax.grid(color=GRID, lw=0.4); ax.tick_params(colors=TEXT)
for s in ax.spines.values(): s.set_color(GRID)

ax = axes[2]
ax.set_facecolor(PANEL)
cumulative = np.cumsum(batch_means)
ax.plot(cumulative, color="#58A6FF", lw=1.2)
ax.axhline(0, color=TEXT, lw=1, ls=":")
ax.fill_between(range(len(cumulative)), cumulative, 0,
                where=cumulative >= 0, alpha=0.2, color=GREEN)
ax.fill_between(range(len(cumulative)), cumulative, 0,
                where=cumulative <  0, alpha=0.2, color=RED)
ax.set_title("Cumulative Batch-Mean PnL", color=TEXT, fontweight="bold")
ax.set_xlabel("Batch #", color=TEXT); ax.set_ylabel("Cumulative PnL", color=TEXT)
ax.grid(color=GRID, lw=0.4); ax.tick_params(colors=TEXT)
for s in ax.spines.values(): s.set_color(GRID)

plt.suptitle("AETHER_CRYSTAL Portfolio PnL Analysis", color=TEXT,
             fontsize=13, fontweight="bold", y=1.01)
plt.tight_layout()
plt.show()
