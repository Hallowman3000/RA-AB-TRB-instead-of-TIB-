# Native verification pending

MetaEditor and the MT5 terminal are absent on this Linux host (`which wine metaeditor64 terminal64` returned no paths). Native compilation, Strategy Tester real ticks and demo execution are all **unrun**. No account orders were submitted. Offline tests cannot certify MT5 execution.

## Windows reproduction

1. Install the broker's MT5 terminal and open **File → Open Data Folder**. Keep chart algorithmic trading disabled. In PowerShell at the repository root, replace the data-folder placeholder with that directory and adjust the installation path for a branded terminal.

   ```powershell
   $data = 'C:\replace-with-terminal-data-directory'
   $dest = Join-Path $data 'MQL5\Experts\TRB'
   New-Item -ItemType Directory -Force -Path $dest | Out-Null
   Copy-Item -Path .\MQL5\*.mq* -Destination $dest
   $editor = 'C:\Program Files\MetaTrader 5\metaeditor64.exe'
   $log = Join-Path $dest 'build.log'
   Start-Process -FilePath $editor -ArgumentList "/compile:`"$dest\Gold.mq5`" /log:`"$log`"" -Wait
   Get-Content $log
   Get-Item "$dest\Gold.ex5"
   ```

   Require a fresh binary and log showing zero errors. Resolve warnings before relying on results. Save build numbers, timestamps, compiler log, artifact version and source revision. Never substitute the reference EX5.
2. Refresh Navigator. For the broker's XAUUSD symbol (name may have a suffix), download bid/ask ticks via **Symbols → Ticks → Request**. Export an ordered sample with all quote updates and exact millisecond times. Record symbol specification including point, digits, tick size, volume limits and steps, stops, freeze, leverage, commission, swap, server time basis and history coverage.
3. Open **View → Strategy Tester → Single**. Choose **TRB\\Gold**, XAUUSD, M1, **Every tick based on real ticks**, a recorded fully covered custom date range after the fitted cutoff, no optimization, local agent, USD 10,000, 1:100 and no delay for baseline. Load `presets/research.set` in Inputs. Verify **DryRun**, demo opt-in false. Start. Verify no submitted requests or deals. Repeat changing only Execution to **TesterOnly**. Never select DemoOnly for these checks.
4. Export tester HTML, deals, agent logs and input sets. Reject synthetic fallback intervals, missing ticks or history errors. Record spread, delay/slippage, costs, trades, profit factor, equity drawdown and skipped decisions. A run with no deals does not verify execution. Repeat with realistic delay and costs. For same-feed parity align the first millisecond and quote flags with offline replay. Compare each bar record (scale, ID, first/last sequence and milliseconds, OHLC, seconds, ticks, plus, minus, threshold), score and belief vectors, decision reasons and bid/ask fills. Capture separate short runs to avoid terminal log throttling.
5. Verify inclusive CopyTicksRange visibility in the actual tester build. Step through Pump with repeated identical and distinct quotes sharing one timestamp, compare callback quote, returned rows and ordinal to the exported sequence. Reject results if the terminal reveals later same-ms ticks before their callback or reorders history. Historical backlog updates inference only. Only a current final quote can trigger management or orders. This can diverge from offline per-tick simulation. Hard stops remain broker-side on open trades. Gaps, quote races or unconfirmed requests may prevent other management.
6. Test spread/session blocks with existing positions, minimum-volume rejection, stop/freeze and margin rejection, trailing monotonicity, duplicate callbacks, rejected/partial requests, foreign magic, mixed netting history and hedging by ticket, all within isolated tester fixtures. Netting requires exclusive symbol use and permits only one leg. Unknown ownership blocks entry. Check order and position history before any restart after an uncertain result. No platform API provides an atomic ownership check and send.

## Restart and safety

Dry run logs signals without creating virtual positions. Dry and tester starts are fresh. DemoOnly additionally requires DemoOptIn, a connected verified demo login and a unique magic per symbol and instance. Do not attach to a live account. No demo trial is authorized here. A future separately authorized demo reconciliation test should compare uninterrupted versus restarted unfinished bars, position tickets, cursor ordinal, signal counts and beliefs. Demo stores a binary snapshot in terminal MQL5/Files keyed by login, symbol and magic before acting. Use an unchanged build, model and stream configuration and immutable complete quote history. Change the model version on every parameter change. Preserve checkpoint files, inspect positions and investigate any mismatch before resuming. An interrupted action can be missed. Pending or uncertain execution needs manual reconciliation. Risk covers quoted loss to stop across owned legs without allowance for gaps, fees or slippage, so actual loss may exceed budget.
