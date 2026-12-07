import numpy as np
import matplotlib.pyplot as plt

##
### Investment range (0 to 100)
##x = np.linspace(0, 100, 500)
##
### Research function
##research = 200_000 * np.log(1 + x) / np.log(1 + 100)
##
### Scale function
##scale = 7 * (x / 100.0)
##
### Plot
##plt.figure()
##plt.plot(x, research, label="Research (logarithmic)")
##plt.plot(x, scale, label="Scale (linear)")
##
### Labels and title
##plt.xlabel("Investment (%)")
##plt.ylabel("Output")
##plt.title("Research vs Scale Growth")
##
### Legend
##plt.legend()
##
##plt.show()


#No speed

maxi = 95
rvals = [200_000 * np.log(1 + i) / np.log(1 + 100) for i in range(maxi)]
scvals = [7 * (i / 100.0) for i in range(maxi)]


profit_grid = np.full((maxi, maxi), np.nan)

results = []

for i in range(maxi):
    for j in range(maxi - i):
        rval = rvals[i]
        scval = scvals[j]
        budget_used = 50000.0 * ((i + j + 101-maxi) / 100.0)
        p = rval * scval - budget_used
            
        profit_grid[i, j] = p
        results.append((p, i, j))


##plt.figure(figsize=(10, 8))
##plt.imshow(profit_grid, origin='lower', aspect='auto')
##plt.colorbar(label='Profit (PnL)')
##plt.xlabel('Scale %')
##plt.ylabel('Research %')
##plt.title('Profit Heatmap (Research vs Scale)')
##plt.show()


top_20 = sorted(results, reverse=True)[:20]

print(f"Top 20 allocations (Profit, Research %, Scale %, Speed {101-maxi}%):\n")
for p, r, s in top_20:
    print(f"Profit: {p:,.2f} | Research: {r}% | Scale: {s}% | Total Used: {r+s+101-maxi}%")
print()


#speed = linear

maxi = 101
rvals = [200_000 * np.log(1 + i) / np.log(1 + 100) for i in range(maxi)]
scvals = [7 * (i / 100.0) for i in range(maxi)]
spvals = [0.1 + ((0.8*i)/100.0) for i in range(maxi)]


profit_grid = np.full((maxi, maxi,maxi), np.nan)

results = []

for i in range(maxi):
    for j in range(maxi - i):
        for k in range(maxi - i - j):
            rval = rvals[i]
            scval = scvals[j]
            spval = spvals[k]
            budget_used = 50000.0 * ((i + j + k) / 100.0)
            p = rval * scval * spval - budget_used
                
            profit_grid[i, j, k] = p
            results.append((p, i, j, k))


top_20 = sorted(results, reverse=True)[:20]

print("Top 20 allocations w/ linear speed (Profit, Research %, Scale %, Speed %):\n")
for p, r, s, sp in top_20:
    print(f"Profit: {p:,.2f} | Research: {r}% | Scale: {s}% | Speed: {sp}% | Total Used: {r+s+sp}%")

