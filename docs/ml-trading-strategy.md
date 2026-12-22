# Proposed ML strategy for daily stock backtests

**Status — Design only.** The current loader accepts five stocks, one at a time, and the simulated exchange runs independently. The larger dataset, training pipeline, historical execution loop and ML agent are planned. There are no model performance results. See the [backtesting plan](backtesting-plan.md) for implementation order.

**Research question** — Can a supervised autoencoder and a multilayer perceptron (MLP) earn more after trading costs than a simpler model using the same information, without taking larger drawdowns or making inference too slow?

## What we take from the Jane Street competitions

| Public solution | Idea to carry over | How we would adapt it |
| --- | --- | --- |
| [Yirun's first-place Market Prediction write-up](https://www.kaggle.com/competitions/jane-street-market-prediction/writeups/cats-trading-yirun-s-solution-1st-place-training-s) | Train the supervised encoder and MLP together inside each time split. Feed the MLP both the original inputs and the learned features. | Predict return magnitudes so we can compare them with costs. The winning team blended its neural model with XGBoost. LightGBM is a separate experiment we propose. |
| [Evgeniia Grigoreva's public sixth-place notebook](https://www.kaggle.com/code/eivolkova/public-lb-6th) for Real-Time Market Data Forecasting, [eighth on the private leaderboard](https://www.kaggle.com/competitions/jane-street-real-time-market-data-forecasting/writeups/evgeniia-grigoreva-private-lb-8th-solution) | The [solution](https://github.com/evgeniavolkova/kagglejanestreet/blob/master/solution.md) used auxiliary targets with recurrent models and measured the cost of inference. | Share a small network across several daily return horizons. Start with a fixed model during each test window so we can isolate the effect of multi-task learning. |

These are participant submissions to two different competitions. Our data, return labels, portfolio rules and evaluation are specific to this project. We need to measure profitability on unseen dates after costs.

## Training across stocks

Collect ten years of daily data for a target of [100 US stocks across 11 sectors](data-sources.md#proposed-training-universe). Fit **one shared model per walk-forward window** using only the training dates in that window. Each example represents one stock at one session close. Score each stock with the same frozen model, then replay one ticker per run. For example, an AAPL decision can use the technology sector's return that day without buying any other stock.

The dataset could contain roughly 252,000 rows before filtering. Pooling gives the model examples from different businesses and volatility conditions. It can also hide stock-specific behavior or favor sectors with more observations. Track sample counts and compare performance by sector. Many stocks react to the same news, so 100 observations on one day still represent one market date.

| Proposed features | Information available at the decision close |
| --- | --- |
| Stock history | Trailing returns, realized volatility, daily range divided by close and volume relative to its trailing average |
| Cross-sectional momentum | Percentile rank of a stock's trailing return among eligible stocks on the same date |
| Sector-relative return | Stock return minus the average return of other eligible stocks in its sector |
| Market breadth | Fraction of eligible stocks with a positive daily return |
| Relative volatility | Stock volatility compared with the median for its peers |

Compute rolling values within each security first. Then group by date using membership and sector information known at that close. Require a minimum number of valid peers chosen before evaluation. Record the coverage and skip a forecast if the required context is missing. Never use a future price to fill a gap. Compare the shared model with and without peer features to test whether the extra data helps.

## First model to evaluate

The existing [historical data loader](../backend/backtesting/data_loader.py) returns adjusted daily open, high, low, close and volume. For each stock, use `history.warmup` to initialize rolling features and `history.sessions` for the requested period. Load earlier training dates separately so changing the feature lookback does not silently change the training period.

1. **At the close of session t**, assemble the stock and peer features above from completed bars. Avoid absolute price levels that can change when historical adjustments are revised.
2. **Define training labels within each stock.** A decision at close t can first trade at open t+1. For a holding period of h trading sessions, the gross return is `open[t + 1 + h] / open[t + 1] - 1`. A Friday signal before a normal Monday open has a one-session label from Monday's open to Tuesday's open. Neither price is available to Friday's model.
3. **Train a supervised autoencoder.** Pass lightly perturbed, standardized features through a small encoder. A decoder reconstructs the clean inputs, while an auxiliary prediction head on the encoded features learns future returns. This gives the encoder a reason to retain predictive information even when it contributes little to reconstruction.
4. **Train the MLP jointly.** Concatenate the original standardized features with the encoding. Use a shared MLP with separate outputs for **1, 5 and 20 sessions**. Minimize a weighted sum of reconstruction error, auxiliary prediction error and per-horizon squared return errors. Scale each target using training data and convert predictions back to decimal returns before trading.

The **one-session forecast** drives the daily decision. The longer horizons supply training signals. Averaging their raw returns would mix holding periods and count overlapping moves repeatedly. At inference, only the encoder and MLP need to run. The decoder and auxiliary head are training aids.

One shared encoder uses fewer parameters than three independent networks, but longer-term targets could hurt the one-session forecast. Keeping the original features alongside the encoding gives the MLP access to signals the encoder might discard. A smaller MLP using just the original inputs may still perform as well, so it belongs in the comparison.

## Training hardware

Use a CPU for data validation, feature preparation, simple baselines and the first inference timing checks. The compact network should also be able to train on a CPU. For repeated walk-forward fits and seed comparisons, try one NVIDIA A100 or H200 GPU allocation with minibatches. Choose the batch size from the memory available to the job. A shared GPU allocation can expose only part of a device's memory.

For scale, 252,000 rows with 64 illustrative features at four bytes each would occupy about 65 MB as a dense input matrix. Training also needs memory for intermediate data, activations, gradients and optimizer state. Measure peak memory and time per fold before increasing model size. Compare CPU and GPU runs on the same split and include data transfer time. No GPU should be required to run the simulator or replay a saved model.

Save a checkpoint after each fold with the data snapshot, membership version, feature definitions, preprocessing, seed, dates and model weights. Keep datasets and training artifacts outside version control. Document hardware and timing with any future results.

## From forecast to position

Keep the first version long-only, with one ticker, whole shares and a choice between cash and a capped long position. The model estimates gross returns. A separate decision rule uses the portfolio, expected costs and risk limits to decide whether to trade.

| Situation at the close | Proposed decision for the next open |
| --- | --- |
| In cash | Estimate affordable shares under the exposure cap using the current close. Enter only if estimated position value × predicted one-session return exceeds estimated round-trip costs plus a safety margin. |
| Already invested | Hold through small forecast changes. Exit if the expected loss from another session exceeds the estimated cost of selling. The entry fee has already been paid. |
| Risk limit breached | Block new exposure and queue an exit if the portfolio breaches its drawdown limit. Keep trading paused for the rest of the run. Risk exits override the forecast. |
| Missing features, stale model or invalid prediction | Skip discretionary trades, record the reason and keep the risk checks active. |

Estimate each side's cost as a flat commission plus traded value times the assumed half-spread and slippage rates. For example, a 0.10% forecast on a $1,000 position implies $1 gross. Two $1 commissions alone make entry unattractive. Estimate sizes from information available at the close and recheck affordability at the actual fill. Never borrow or sell more shares than held.

The cost estimate influences the decision. Only actual fills affect the ledger. Start with the plan's commission-only replay, then repeat with adverse spread and slippage assumptions applied to fill prices. Daily bars cannot reveal the historical bid and ask. Report the assumptions and avoid charging the same spread twice.

## Where this fits in the backend

| Component | Current behavior | Proposed integration |
| --- | --- | --- |
| `backend/strategies/` | Empty package | Train offline. Save the feature order, preprocessing, model weights, training cutoff and configuration together. Load a frozen version for each evaluation window. Keep training out of API requests and simulation steps. |
| `backend/backtesting/` | Loads and validates one ticker per request | Look up the selected ticker's dated feature row and the model trained before that window. The risk and cost rule returns a target. The planned execution and portfolio modules size the order, fill at the next open, charge fees and mark holdings at the close. |
| [Simulation agents](../backend/simulation/agents.py) and [order book](../backend/simulation/order_book.py) | `Agent.decide()` returns `OrderRequest` objects. [Simulation](../backend/simulation/simulation.py) submits them, handles partial fills and updates ledgers. | A later agent adapter would translate target changes into limit orders, account for outstanding orders and reconcile actual fills. It would need a funded budget because simulated ledgers start at zero and allow negative balances. |

The historical replay should use recorded opens. The simulated exchange generates its own prices. A simulation step has no fixed duration, and the agent's price history lacks daily OHLCV. Before testing an ML agent, define comparable observations and train or validate on that input format. The separate manual `POST /orders` book cannot route trades into a simulation.

## Walk-forward evaluation

1. Split the entire universe by trading date. Every stock on a date must belong to the same split. Reserve the latest block for a final check. On earlier dates, train on the oldest window, tune on the following window and evaluate on the next unseen window. Advance by one test window and repeat. Keep test windows disjoint and report their dates.
2. At each boundary, remove examples whose latest label reaches into the next window. For the 20-session target the last required price is open t+21. Fit preprocessing, the encoder and all prediction heads from scratch on training data only. Use validation for early stopping, loss weights and trading thresholds. Freeze these choices before scoring the next window.
3. Replay every candidate with identical dates, starting cash, commission assumptions and execution timing. Include cash, buy and hold, a simple momentum rule and a linear return model. Give all forecasting models the same trading rule and risk limits. Compare the full network with a plain MLP and with versions that remove one component at a time, first reconstruction and then the longer-horizon targets.
4. Report each window and ticker, including losses and no-trade windows. Summarize the distribution of results by sector and across stocks. Each replay has its own starting cash, so adding profits or averaging Sharpe ratios cannot establish a portfolio return. Repeat across seeds and higher costs. Use the reserved period once after selecting the approach.

| Measure | What to report on unseen dates |
| --- | --- |
| Profitability | Final marked portfolio value minus starting cash, net return, gross profit before costs, fees, turnover and trade count. Include the difference from buy and hold. |
| Sharpe ratio | Mean daily net return divided by its sample standard deviation, multiplied by √252, assuming zero risk-free rate. Report as undefined for zero variance or fewer than two returns. |
| Maximum drawdown | Worst percentage decline from the running portfolio peak, including starting cash. |
| Inference latency | Median and 95th percentile milliseconds for a single stock and for scoring a full date's eligible stocks. Report hardware, batch size, model-only time and the time from feature preparation through the risk decision. Report cold start separately and exclude downloads and training. |

Shared market shocks and overlapping labels limit the independent evidence in the sample. Selecting today's surviving stocks would bias the historical results. Reconstruction can reward irrelevant features, and repeated tuning can turn a test window into training data. Keep the network small, limit the search in advance and record unsuccessful variants.

**Decision rule for model selection** — Set drawdown and latency limits before evaluation. Keep the simpler model unless the more complex one improves net profitability and Sharpe across multiple windows and tickers while staying within both limits.

## Later experiments, in order

1. **LightGBM ensemble.** Train trees on the same features and dates. Compare the standalone tree model and a fixed equal blend of one-session forecasts with the neural model. Keep the extra inference cost only if their errors differ enough to improve net results.
2. **Market regime detection.** Use trailing volatility and trend with thresholds fitted on training dates. First report results by regime. Only then test a rule that reduces exposure in unstable conditions. Small regime samples make separate models easy to overfit.
3. **Dynamic ensemble weighting.** Compare fixed weights with bounded weights based on recent out-of-sample forecast errors. Update only when the relevant returns have been observed. Fall back to equal weights when evidence is sparse. Track extra turnover and lag after regime changes.

**Deferred** — Reinforcement learning would require a credible reward and execution environment. Transformers would add training and inference costs before we have evidence that longer sequences improve results. Revisit either only after the supervised comparisons expose a specific limitation.
