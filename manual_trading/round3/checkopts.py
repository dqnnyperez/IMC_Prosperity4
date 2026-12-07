maxprofit = [-1, -1]
profits = []


prices = []
for i in range(670, 921, 5):
    prices.append(i)
#print(prices)


for bid in range(671, 921, 5):
    nt = ((bid - prices[0]) // 5) + 1
    profit = (920 - bid) * nt
    if profit > maxprofit[1]:
        maxprofit[0] = bid
        maxprofit[1] = profit

    profits.append((bid, profit))

#print(maxprofit)
#print(profits)

#print()
#print()
fmps = []
for j in range(len(profits)):
    final = [profits[j]]
    
    nmaxprofit = [-1, 0]


    nprices = []
    for i in range(profits[j][0]+4, 921, 5):
        nprices.append(i)
    #print(nprices)


    for bid in range(nprices[0]+1, 921, 5):
        nt = ((bid - nprices[0]) // 5) + 1
        profit = (920 - bid) * nt
        if profits[j][0] == 751:
            print(bid, profit)
        if profit > nmaxprofit[1]:
            nmaxprofit[0] = bid
            nmaxprofit[1] = profit

    #print(nmaxprofit)
    #print(nprofits)
    final.append((nmaxprofit[0], nmaxprofit[1]))
    final.append(final[0][1]+final[1][1])
    fmps.append(final)

for i in fmps:
    print(i)




