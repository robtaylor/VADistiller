# Subpixel DTW

# pip3 install dtw-python
import dtw
import numpy as np
from scipy.signal import correlate
# import matplotlib.pyplot as plt 

def subpixel_dtw(t, x, y)  :
    """
    Subpixel dynamic time warping on signals *x* and *y* 
    with common scale *t*. 

    Returns txw, tyw, ix, and ify where txw and tyw are DTW 
    time scales, ix is integer the DTW path for x and ify is the 
    DTW fractional index path for y. 
    """
    alignment=dtw.dtw(x, y)
    print(np.abs(alignment.index1-alignment.index2).max())
    
    n = x.shape[0]
    jpath = []

    for i, j in zip(alignment.index1, alignment.index2):
        # print("i, j", i, j)

        # Extract 2 points to the left, 2 points to the right
        if i>=2 and i<=n-3 and j>=2 and j<=3:
            # Can do subpixel correction if there are enough pixels to the left and right
            w_x = x[(i-2):(i+3)]
            w_y = y[(j-2):(j+3)]
            w_tx = t[(i-2):(i+3)]
            w_ty = t[(j-2):(j+3)]

            # print("  w tx", w_tx)
            # print("  w ty", w_ty)

            # Shift scales so that 0 corresponds to i and j
            w_tx = w_tx - w_tx[2]
            w_ty = w_ty - w_ty[2]

            # print("  w tx", w_tx)
            # print("  w ty", w_ty)

            # Interpolate to uniform scale
            dt = min(np.diff(w_tx).min(), np.diff(w_ty).min())/5
            wi_tx = np.arange(np.ceil(w_tx[0]/dt)*dt, w_tx[-1], dt)
            wi_ty = np.arange(np.ceil(w_ty[0]/dt)*dt, w_ty[-1], dt)
            wi_x = np.interp(wi_tx, w_tx, w_x)
            wi_y = np.interp(wi_ty, w_ty, w_y)

            # plt.plot(wi_tx, wi_x)
            # plt.plot(wi_ty, wi_y)
            # plt.show()

            # print("wi tx", wi_tx)
            # print("wi ty", wi_ty)
            # print("wi x", wi_x)
            # print("wi y", wi_y)

            # Correlate
            c = correlate(wi_x, wi_y, mode='full', method='auto')
            peak_i = np.argmax(c)
            lags = np.arange(-len(wi_y) + 1, len(wi_x))
            best_lag = lags[peak_i]

            # Quadratic interpolation
            qy = c[(peak_i-1):(peak_i+2)]
            qx = np.array([-1, 0, 1])
            a, b, _ = np.polyfit(qx, qy, 2)
            if a!=0:
                xmax = -b/(2*a)
                if xmax>-1 and xmax<1:
                    best_lag += xmax

                # print(xmax, lags.shape, c.shape)
                # plt.plot(lags*dt, c)
                # plt.show()

            # Convert interpolated index to time
            t_lag = best_lag*dt

            # Put on timescale of y
            tyj_shifted = t[j]+t_lag
            
            # print("t_lag", t_lag, "tyj_shifted", tyj_shifted)

            # Get index in original scale
            j_frac = np.interp(tyj_shifted, t, np.arange(t.shape[0]))
            if j_frac>=0 and j_frac<=t.shape[0]:
                jpath.append(j_frac)
            else:
                jpath.append(j)
        else:
            jpath.append(j)
    
    txw = t[alignment.index1]
    iscl = np.arange(t.shape[0])
    jpath = np.array(jpath)
    tyw = np.interp(jpath, iscl, t)
    return txw, tyw, alignment.index1, jpath

if __name__=="__main__":
    import matplotlib.pyplot as plt 

    t = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 1, 2.8, 2.9, 2.95, 3, 3.05, 3.1, 3.15, 3.2, 5, 6])
    t = np.atanh(np.arange(-0.99, 0.99, 0.01))
    t = np.arange(0, 6, 0.01)
    t = t-t[0]
    x = np.tanh(-(t-3)*1e1)
    y = np.tanh(-(t-3.05 )*1e1)

    plt.plot(t, x, 'r.-')
    plt.plot(t, y, 'g.-')
    plt.title("signals")
    plt.show()
    
    txw, tyw, _, _ = subpixel_dtw(t, x, y)
    xi = np.interp(txw, t, x)
    yi = np.interp(tyw, t, y)
    
    plt.plot(txw, tyw-txw)
    plt.title("time delta")
    plt.show()

    plt.plot(txw, xi-yi)
    plt.title("signal delta")
    plt.show()
