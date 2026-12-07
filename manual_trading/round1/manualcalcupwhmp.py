import numpy as np
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import copy

def profit(obook, user_strat, user_price, user_vol, good_val):
    #check if user is selling or buying and add that amount to the order book
    if user_strat == "b":
        if user_price in obook["bids"]:
            obook["bids"][user_price] += user_vol
        else:
            obook["bids"][user_price] = user_vol

    else:
        if user_price in obook["asks"]:
            obook["asks"][user_price] += user_vol
        else:
            obook["asks"][user_price] = user_vol
    
    #get the info we need for clearing price and bid willingness at different prices
    vols_sold, bids, asks = clearing_calc(obook)
    
    #retriee clearing price
    clearing_price = 0
    clearing_vol = 0
    for price in vols_sold.keys():
        if vols_sold[price] > clearing_vol or (vols_sold[price] == clearing_vol and price > clearing_price):
            clearing_price = price
            clearing_vol = vols_sold[price]
    

    #buy strat, figure our how much of user's order gets filled and return profit
    if user_strat == "b":
        if user_price < clearing_price:
            return 0

        if (user_price+1) in bids:
            amount_bought = clearing_vol - bids[user_price + 1]
        else:
            amount_bought= clearing_vol
        
        atum = obook["bids"][user_price]
        if atum <= amount_bought:
            amount_bought = user_vol
        else:
            amount_bought = max(0, amount_bought - (atum - user_vol))
        
        return amount_bought*(good_val - clearing_price)

    #sell strat, figure our how much of user's order gets filled and return profit
    if user_strat == "s":
        if user_price > clearing_price:
            return 0

        if (user_price-1) in asks:
            amount_sold = clearing_vol - asks[user_price - 1]
        else:
            amount_sold= clearing_vol
        
        atum = obook["asks"][user_price]
        if atum <= amount_sold:
            amount_sold = user_vol
        else:
            amount_sold = max(0, amount_sold - (atum - user_vol))

        return amount_sold*(clearing_price - good_val)
    

#calculates bids and asks at different prices
def clearing_calc(obook):
    bids = obook["bids"]
    asks = obook["asks"]
    
    lowest = 100
    highest = 0

    for i in bids:
        if i < lowest:
            lowest = i
        if i > highest:
            highest = i

    for i in asks:
        if i < lowest:
            lowest = i
        if i > highest:
            highest = i

    vols = {}
    bvols = {}
    avols = {}
    
    for i in range(lowest, highest+1):
        bidvol = 0
        askvol = 0
        for bid in bids:
            if bid >= i:
                bidvol += bids[bid]
        for ask in asks:
            if ask <= i:
                askvol += asks[ask]
        vols[i] = min(bidvol, askvol)
        bvols[i] = bidvol
        avols[i] = askvol

    return vols, bvols, avols




# Bids: price -> volume (sorted high to low)
# Asks: price -> volume (sorted low to high)

dryland_flax = {
    "bids": {
        30: 30000,
        29: 5000,
        28: 12000,
        27: 28000,
    },
    "asks": {
        28: 40000,
        31: 20000,
        32: 20000,
        33: 30000,
    }
}

ember_mushroom = {
    "bids": {
        20: 43000,
        19: 17000,
        18: 6000,
        17: 5000,
        16: 10000,
        15: 5000,
        14: 10000,
        13: 7000,
    },
    "asks": {
        12: 20000,
        13: 25000,
        14: 35000,
        15: 6000,
        16: 5000,
        17: 0,
        18: 10000,
        19: 12000,
    }
}


#print(clearing_calc(dryland_flax))
#print(profit(dryland_flax,'b',30, 10000, 30))



goods = {
    "Dryland Flax": (dryland_flax, 30),
    "Ember Mushroom": (ember_mushroom, 19.9),
}

price_range = range(10, 45)
vol_range = list(range(1000, 101000, 1000))
vol_range += list(range(999, 101000, 1000))
vol_range.sort()

fig, axes = plt.subplots(2, 2, figsize=(18, 13))
fig.patch.set_facecolor('#0e1117')

cmap_buy  = mcolors.LinearSegmentedColormap.from_list("buy",  ["#0e1117", "#1a3a1a", "#2ecc71"])
cmap_sell = mcolors.LinearSegmentedColormap.from_list("sell", ["#0e1117", "#3a1a1a", "#e74c3c"])

best_results = {}

for col, (good_name, (obook, gval)) in enumerate(goods.items()):
    for row, strat in enumerate(["b", "s"]):
        ax = axes[row][col]
        ax.set_facecolor('#0e1117')

        Z = np.zeros((len(vol_range), len(price_range)))
        for vi, vol in enumerate(vol_range):
            for pi, price in enumerate(price_range):
                Z[vi, pi] = profit(copy.deepcopy(obook), strat, price, vol, gval)
        Z = np.maximum(Z, 0)
        cmap = cmap_buy if strat == "b" else cmap_sell
        im = ax.imshow(Z, aspect='auto', cmap=cmap, origin='lower',
                       extent=[price_range.start - 0.5, price_range.stop - 0.5,
                               -0.5, len(vol_range) - 0.5])

        ax.set_xticks(list(price_range))
        ax.set_xticklabels([str(p) for p in price_range], fontsize=7, color='#aaaaaa', rotation=45)
        ax.set_yticks(range(len(vol_range)))
        ax.set_yticklabels([f"{v//1000}k" for v in vol_range], fontsize=8, color='#aaaaaa')

        for spine in ax.spines.values():
            spine.set_edgecolor('#333333')

        strat_label = "BUY" if strat == "b" else "SELL"
        ax.set_title(f"{good_name} — {strat_label}", color='white', fontsize=13,
                     fontweight='bold', pad=10)
        ax.set_xlabel("Price", color='#888888', fontsize=9)
        ax.set_ylabel("Volume", color='#888888', fontsize=9)

        cbar = fig.colorbar(im, ax=ax, pad=0.02)
        cbar.ax.yaxis.set_tick_params(color='#aaaaaa', labelcolor='#aaaaaa', labelsize=8)
        cbar.outline.set_edgecolor('#333333')

        # find best
        best_idx = np.unravel_index(np.argmax(Z), Z.shape)
        best_vol = vol_range[best_idx[0]]
        best_price = list(price_range)[best_idx[1]]
        best_profit = Z[best_idx]

        ax.plot(best_price, best_idx[0], 'w*', markersize=14, zorder=5)

        key = f"{good_name} {strat_label}"
        best_results[key] = {"price": best_price, "volume": best_vol, "profit": best_profit}

fig.suptitle("Auction Profit Heatmaps", color='white', fontsize=17,
             fontweight='bold', y=1.01)
plt.tight_layout()
plt.savefig("heatmaps.png", dpi=150, bbox_inches='tight', facecolor=fig.get_facecolor())
plt.show()

print("\n" + "="*55)
print("  BEST ORDERS PER STRATEGY")
print("="*55)
for key, v in best_results.items():
    print(f"\n{key}")
    print(f"  Price:  {v['price']}")
    print(f"  Volume: {v['volume']:,}")
    print(f"  Profit: {v['profit']:,.1f} XIRECs")
print("="*55)
