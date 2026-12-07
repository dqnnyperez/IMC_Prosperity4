import numpy as np
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import copy

def profit(obook, user_strat, user_price, user_vol, good_val):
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
    
    vols_sold, bids, asks = clearing_calc(obook)
    
    clearing_price = 0
    clearing_vol = 0
    for price in vols_sold.keys():
        if vols_sold[price] > clearing_vol or (vols_sold[price] == clearing_vol and price > clearing_price):
            clearing_price = price
            clearing_vol = vols_sold[price]

    if user_strat == "b":
        if user_price < clearing_price:
            return 0
        amount_bought = asks[clearing_price] - (bids[clearing_price] - user_vol)
        return amount_bought*(good_val - clearing_price)

    if user_strat == "s":
        if user_price > clearing_price:
            return 0
        amount_sold = bids[clearing_price] - (asks[clearing_price] - user_vol)
        return amount_sold*(clearing_price - good_val)
    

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
print(profit(ember_mushroom,'b',18, 25000, 19.9))


