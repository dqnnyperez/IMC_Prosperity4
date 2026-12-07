from scipy.stats import norm
import numpy as np

def weeks_to_years(w):
    return (w * 5.0) / 252.0


def black_scholes(option_type, sigma, K, S, T, r):
    """
    Black-Scholes option pricing model
    """
    d1 = (np.log(S / K) + (r + sigma**2 / 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)

    if option_type == "call":
        price = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    else:
        price = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)

    return price



stock_pr = 50.0
r = 0
vol = 2.51



print(black_scholes("put",  vol, 50, stock_pr, weeks_to_years(3), r))
print(black_scholes("call",  vol, 50, stock_pr, weeks_to_years(3), r))
print(black_scholes("put",  vol, 35, stock_pr, weeks_to_years(3), r))
print(black_scholes("put",  vol, 40, stock_pr, weeks_to_years(3), r))
print(black_scholes("put",  vol, 45, stock_pr, weeks_to_years(3), r))
print(black_scholes("call",  vol, 60, stock_pr, weeks_to_years(3), r))
print(black_scholes("put",  vol, 50, stock_pr, weeks_to_years(2), r))
print(black_scholes("call",  vol, 50, stock_pr, weeks_to_years(2), r))


