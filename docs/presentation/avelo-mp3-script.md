# Avelo MP3 presentation script

### 1. Avelo (Yasmin)

Hi everyone, we’re Jennifer, Ellie, Yasmin, and Anika, and our project is called Avelo.

### 2. Recap (Yasmin)

As a quick recap, Avelo aims to predict bike and dock availability at Bike Share Toronto stations several minutes into the future. Our goal is to help riders find a bike or an open dock when they arrive. In MP2, we built the data collection pipeline and explored how to make those predictions. For MP3, we focused on testing forecasting methods, building a working prototype, and getting feedback from riders.

### 3. What Riders Told Us (Yasmin)

A lot of people in our peer reviews said we needed to survey Bike Share Toronto riders. One person suggested posting in the torontobiking subreddit, so that’s where we shared the survey.

We got 73 responses, including 71 from people who had used Bike Share Toronto. Of those riders, 86 percent said they’d found an empty station or a full dock at least sometimes. Sixty-two percent of riders rated short-term predictions four or five out of five for usefulness, and 70 percent worried the predictions might be inaccurate. Overall, the riders we heard from described the same problem we set out to solve. For Avelo to be useful, we need to make sure riders can rely on our forecasts when deciding where to go.

### 4. MP3 Results: Data Storage at Scale (Yasmin)

In MP2, we started collecting station data and storing it in Neon. At one snapshot every five minutes, that’s about 310,000 station records a day. Keeping every snapshot in Neon would put us up against the free-tier storage limit, but we still need that history to train and test our forecasts. Our plan is to keep a short window of recent data in Neon for live predictions and move older snapshots to Google Cloud Storage as compressed Parquet files. We’ll process those archived snapshots offline to calculate patterns like typical availability by time of day and use them to train and test our models. Before removing anything from Neon, we’ll check that the archived files open and contain the same number of records.

### 5. MP3 Results: End to End (Jennifer)

We used historical snapshots to build a lookup table for bike and dock availability five, ten, and fifteen minutes ahead. For example, the table tells us how often a station with one bike during evening rush still had a bike fifteen minutes later. The backend takes the current count from the live feed, looks up that probability, and ranks nearby stations by walking time and availability.

### 6. MP3 Results: Data (Jennifer)

We found a gap in our collector and used a public archive for the first experiments. About 22 percent of stations changed bike counts between July snapshots, compared with roughly half a percent to five percent in our January sample. That’s why we started with July.

### 7. MP3 Results: Forecast vs Live Count (Ellie)

We trained on July seventh through seventeenth and tested on the next three days. Compared with assuming the live count would stay the same, the lookup table reduced probability error by 9 to 19 percent. We measured this with the Brier score, where lower is better. At the prototype’s 50 percent cutoff, the forecast mainly changed which stations ranked first.

### 8. MP3 Results: Does a Forecast Help Riders? (Ellie)

We also replayed 37,600 trips per mode and checked what each station actually had when the simulated rider arrived. When the nearest station showed one or two bikes, our best forecast cut failed pickups from 7.7 to 4 percent, for about 23 extra seconds of walking.

### 9. MP3 Results: Which Forecast Works Best (Ellie)

Boosted trees performed about the same as the random forest. What helped was giving the forest each station’s own history. At an 80 percent cutoff, that brought failed pickups down from 4.9 to 4 percent in the same low-bike case. So far, that’s one summer weekend of test data.

### 10. Prototype: Avelo on iPhone (Anika)

Here’s the iPhone prototype we tested with live data. It uses the lookup table and shows the recommended station, how long it takes to walk there, the current count, and the chance on arrival. There’s also a dock mode, and stations with stale reports don’t get a forecast.

### 11. Live Test near U of T (Anika)

In our December third test near U of T, the closest station had a forecast of just 9 percent. Balanced picked Queen’s Park and Hoskin, a five-minute walk with a 90 percent chance. Most reliable sent us one minute farther, with a 99 percent chance.

### 12. Peer Critiques: What We Did (Anika)

Three peer critiques shaped this milestone. We gathered rider feedback through the survey, tested the forecast on days it hadn’t seen, and designed a plan to archive older snapshots. We deferred mid-ride alerts to keep the scope manageable. We also kept multiple stations in scope because riders need to compare nearby options.

### 13. Project Organization and Teamwork (Jennifer)

In general, we worked well together as a team. We met every Friday at 4 p.m. on Discord and used GitHub Projects to keep track of who was doing what. Having clear owners meant we could work on different parts of Avelo at the same time, and the Friday meetings gave us a chance to check how those pieces fit together before the demo. That worked well for us, and we’ll likely continue with the same team for our capstone project.

### 14. Intellectual Property (Jennifer)

All four team members jointly own Avelo’s original intellectual property. We verified that the station-status feed we used is covered by Toronto’s open-data licence, which allows reuse with attribution. The GitHub archive publishes no separate licence.

### 15. Lessons Learned and AI Usage (Ellie)

Claude helped us with scripts, implementation, and debugging. We checked its suggestions by running the code ourselves and testing forecasts on held-out data. We also learned to check the data early and set up alerts when collection fails.

### 16. Carrying Avelo into SE 490 (Anika)

In SE 490, we’ll add alerts when collection stalls, test the forest with station history and weather across seasons, and get the app into riders’ hands through TestFlight. By SE 491, success means the forecast beats the live count on unseen data in every season and runs live in the app.

### 17. Thank you! (Anika)

Thank you!
