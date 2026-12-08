# Avelo MP3 presentation script

**Run time:** About 5 minutes at a rehearsed pace. Use the slide titles as advance cues and read the paragraphs aloud.

| Time | Speaker | Slides in deck order |
| --- | --- | --- |
| 0:00–1:15 | Jennifer Li | 1–4 |
| 1:15–2:30 | Ellie Liang | 5–7 |
| 2:30–3:45 | Anika Sharma | 8–10 |
| 3:45–5:00 | Yasmin Motahhary | 11–16 |

## Jennifer Li · 0:00–1:15

### 1. Avelo

Hi everyone. We’re Jennifer, Ellie, Anika, and Yasmin. For MP3, we built and tested Avelo, an arrival-time forecast for Bike Share Toronto.

### 2. Recap

Imagine the map shows one bike and you’re fifteen minutes away. During evening rush, there’s about a one-in-six chance the station will be empty when you get there. That’s the problem behind our Advanced Technology project. We measure an arrival-time forecast against the live count and show how it works in an iPhone app.

### 3. MP3 Results — End to End

We use historical snapshots to estimate bike and dock availability five, ten, and fifteen minutes ahead. The backend combines those estimates with live counts and ranks the twelve nearest stations by walking time and the chance of finding the bike or dock you need.

### 4. MP3 Results — Data

Our collector stopped after two test runs, so we turned to a public archive. Counts changed at about 22 percent of stations between July snapshots, versus roughly 0.5 to 5 percent in our January sample. That’s why we started with July. Ellie, how did the forecast do?

## Ellie Liang · 1:15–2:30

### 5. MP3 Results — Forecast vs Live Count

We trained on July seventh through seventeenth and tested on the next three days. The lookup table reduced Brier score, a measure of probability error, by 9 to 19 percent. At the prototype’s 50 percent cutoff, both methods consider the same stations. The forecast can change which one comes first.

### 6. MP3 Results — Does a Forecast Help Riders?

We replayed 37,600 trips per mode using those same three test days and checked what was available when each simulated rider arrived. When the nearest station showed one or two bikes, our best forecast cut failures from 7.7 to 4 percent, for 23 extra seconds of walking. Across all bike trips, failures fell from 2.4 to 1.3 percent.

### 7. MP3 Results — Which Forecast Works Best

In that low-bike case, boosted trees barely improved on the random forest. Adding station history brought the forest down from 4.9 to 4 percent at an 80 percent cutoff. That’s one summer weekend. Anika will show how we plan to collect enough data to test across seasons.

## Anika Sharma · 2:30–3:45

### 8. MP3 Results — Data Storage at Scale

At one snapshot every five minutes, we’d collect around 310,000 station records a day. We propose keeping a week of recent data in Neon for future live predictions. We’d export older snapshots as Parquet files in Google Cloud Storage, check that they’re readable and the row counts match, then remove the verified rows from Neon.

### 9. Prototype — Avelo on iPhone

The current iPhone prototype uses the lookup table with the live feed. It shows the recommended station, walking time, current bike count, and arrival chance as twenty dots. Fastest, Balanced, and Most reliable let riders choose how much extra walking they’ll accept. If a station hasn’t reported, the app leaves the forecast blank.

### 10. Live Test near U of T

In our December third test, the nearest station had a forecast of just 9 percent. Balanced picked Queen’s Park and Hoskin, a five-minute walk with a 90 percent chance. Most reliable sent us one minute farther to Huron and Harbord for 99 percent. Yasmin will take us through what riders told us about choices like these.

## Yasmin Motahhary · 3:45–5:00

### 11. What Riders Told Us

Among the 54 riders we surveyed, 87 percent ran into empty stations or full docks at least sometimes. And 72 percent worried about accuracy. We’ll test what confidence level riders would act on.

### 12. Peer Critiques — What We Did

Our peers asked for rider input and forecast results. We responded with the survey, a Reddit discussion, and tests on held-out days.

### 13. Project Organization and Teamwork

We used Friday check-ins, GitHub Projects, and pull requests. Most of the build landed in two days, so next term we’ll meet twice a week.

### 14. Intellectual Property

We’ll update the app licence, document shared ownership, and confirm the archive’s terms. Integration with Bike Share Toronto is one possible path.

### 15. Lessons Learned and AI Usage

Claude helped with implementation and debugging. We ran the pipeline ourselves and checked results on held-out data.

### 16. Carrying Avelo into SE 490

Next we’ll add collector alerts, test a full year of data with weather, and get the app into riders’ hands through TestFlight. By SE 491, we want a live forecast that beats the live count on unseen data in every season. Thank you.
