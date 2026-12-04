import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import MapView, { Marker, type MapPressEvent } from "react-native-maps";

// Your laptop's address on the same Wi-Fi as your phone (see README step 4).
// Example: "http://192.168.1.23:8000". Not "localhost": on the phone that means the phone.
const API_URL = "http://172.20.10.3:8000";

const PLACES = [
  { label: "Union Station", lat: 43.6453, lon: -79.3806 },
  { label: "U of T", lat: 43.6629, lon: -79.3957 },
  { label: "Kensington", lat: 43.6539, lon: -79.3995 },
  { label: "Rogers Centre", lat: 43.6426, lon: -79.3871 },
];

const RELIABILITY = [
  { label: "Fastest", lambda: 5 },
  { label: "Balanced", lambda: 10 },
  { label: "Most reliable", lambda: 20 },
];

type Mode = "bike" | "dock";
type Place = { label: string; lat: number; lon: number };

type Station = {
  station_id: string;
  name: string;
  lat: number;
  lon: number;
  walk_min: number;
  count_now: number | null;
  state: "ok" | "unlikely" | "stale" | "not_available" | "no_forecast";
  horizon_min: number | null;
  data_age_s: number | null;
  p_success: number | null;
};

type Recommendation = {
  best: Station | null;
  reason: string;
  stations: Station[];
  model: { trained_on_utc: [string, string] };
};

const C = {
  bg: "#EDF1EE",
  card: "#FFFFFF",
  ink: "#17313A",
  muted: "#5F7279",
  line: "#D5DDDA",
  go: "#14855A",
  option: "#3E7CB1",
  maybe: "#C98410",
  empty: "#C5CFCC",
  stop: "#B23A2A",
};

function chanceColor(p: number) {
  return p >= 0.85 ? C.go : p >= 0.5 ? C.maybe : C.stop;
}

/** 20 dots, one per 5%: how many of 20 trips find a bike/dock on arrival. */
function Dots({ p, size = 10 }: { p: number; size?: number }) {
  const filled = Math.round(p * 20);
  const color = chanceColor(p);
  return (
    <View style={styles.dots} accessibilityLabel={`About ${filled} in 20 trips succeed`}>
      {Array.from({ length: 20 }, (_, i) => (
        <View
          key={i}
          style={{
            width: size,
            height: size,
            borderRadius: size / 2,
            marginRight: size * 0.35,
            marginBottom: size * 0.35,
            backgroundColor: i < filled ? color : C.empty,
          }}
        />
      ))}
    </View>
  );
}

function Segmented<T extends string | number>({
  options,
  value,
  onChange,
}: {
  options: { label: string; value: T }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <View style={styles.segmented}>
      {options.map((o) => {
        const active = o.value === value;
        return (
          <Pressable
            key={String(o.value)}
            onPress={() => onChange(o.value)}
            accessibilityRole="button"
            accessibilityState={{ selected: active }}
            style={[styles.segment, active && styles.segmentActive]}
          >
            <Text style={[styles.segmentText, active && styles.segmentTextActive]}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

function stateNote(s: Station, mode: Mode) {
  switch (s.state) {
    case "unlikely":
      return `Probably no ${mode} when you arrive`;
    case "stale":
      return "No recent update from this station";
    case "not_available":
      return mode === "bike" ? "Not renting right now" : "Not accepting returns";
    case "no_forecast":
      return "No forecast available";
    default:
      return null;
  }
}

export default function App() {
  const [mode, setMode] = useState<Mode>("bike");
  const [lambda, setLambda] = useState(10);
  const [place, setPlace] = useState<Place>(PLACES[0]);
  const [data, setData] = useState<Recommendation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const url = `${API_URL}/recommend?lat=${place.lat}&lon=${place.lon}&mode=${mode}&lambda_min=${lambda}`;
      const res = await fetch(url);
      if (!res.ok) throw new Error(`The server answered ${res.status}.`);
      setData(await res.json());
    } catch (e) {
      setData(null);
      setError(
        `Can't reach the Avelo server at ${API_URL}. Check that the backend is running with --host 0.0.0.0 and that your phone and laptop are on the same network.`
      );
    } finally {
      setLoading(false);
    }
  }, [mode, lambda, place]);

  useEffect(() => {
    load();
  }, [load]);

  const best = data?.best ?? null;
  const others = data?.stations.filter((s) => s.station_id !== best?.station_id) ?? [];
  const noun = mode === "bike" ? "bike" : "dock";

  const onMapPress = (e: MapPressEvent) => {
    if (e.nativeEvent.action === "marker-press") return; // tapping a pin shouldn't move you
    const { latitude, longitude } = e.nativeEvent.coordinate;
    setPlace({ label: "Pinned spot", lat: latitude, lon: longitude });
  };

  const pinColor = (s: Station) =>
    s.station_id === best?.station_id ? C.go : s.state === "ok" ? C.option : s.state === "unlikely" ? C.stop : C.muted;

  return (
    <View style={styles.screen}>
      <StatusBar style="dark" />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      >
        <Text style={styles.brand}>Avelo</Text>
        <Text style={styles.subtitle}>Where to go for a {noun} that will still be there</Text>

        <Segmented
          options={[
            { label: "Find a bike", value: "bike" as Mode },
            { label: "Find a dock", value: "dock" as Mode },
          ]}
          value={mode}
          onChange={setMode}
        />

        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.places}>
          {PLACES.map((p) => (
            <Pressable
              key={p.label}
              onPress={() => setPlace(p)}
              accessibilityRole="button"
              style={[styles.chip, p.label === place.label && styles.chipActive]}
            >
              <Text style={[styles.chipText, p.label === place.label && styles.chipTextActive]}>
                {p.label}
              </Text>
            </Pressable>
          ))}
        </ScrollView>

        <View style={styles.mapWrap}>
          <MapView
            key={`${place.lat},${place.lon}`}
            style={styles.map}
            initialRegion={{ latitude: place.lat, longitude: place.lon, latitudeDelta: 0.016, longitudeDelta: 0.016 }}
            onPress={onMapPress}
          >
            <Marker
              coordinate={{ latitude: place.lat, longitude: place.lon }}
              anchor={{ x: 0.5, y: 0.5 }}
              zIndex={1000}
              title="You are here"
            >
              <View style={styles.youHalo}>
                <View style={styles.youDot} />
              </View>
            </Marker>
            {data?.stations.map((s) => (
              <Marker
                key={s.station_id}
                coordinate={{ latitude: s.lat, longitude: s.lon }}
                pinColor={pinColor(s)}
                title={s.name}
                description={
                  `${s.count_now ?? "?"} ${noun}${s.count_now === 1 ? "" : "s"} now` +
                  (s.p_success != null ? `, ${Math.round(s.p_success * 100)}% on arrival` : "")
                }
              />
            ))}
          </MapView>
        </View>
        <Text style={styles.hint}>
          The blue dot is you. Green is the pick, blue pins are other options, red are probably empty. Tap the map to move the dot.        
        </Text>

        {error && (
          <View style={styles.errorBox}>
            <Text style={styles.errorText}>{error}</Text>
            <Pressable onPress={load} style={styles.retry} accessibilityRole="button">
              <Text style={styles.retryText}>Try again</Text>
            </Pressable>
          </View>
        )}

        {!data && !error && <ActivityIndicator style={{ marginTop: 40 }} color={C.ink} />}

        {data && (
          <View style={styles.hero}>
            {best && best.p_success != null ? (
              <>
                <Text style={styles.heroLabel}>Go to</Text>
                <Text style={styles.heroName}>{best.name}</Text>
                <Text style={styles.heroWalk}>
                  {Math.round(best.walk_min)} min walk · {best.count_now} {noun}
                  {best.count_now === 1 ? "" : "s"} there now
                </Text>
                <Dots p={best.p_success} size={13} />
                <Text style={[styles.heroChance, { color: chanceColor(best.p_success) }]}>
                  About {Math.round(best.p_success * 20)} in 20 trips find a {noun} on arrival
                </Text>
                <Text style={styles.reason}>{data.reason}</Text>
              </>
            ) : (
              <>
                <Text style={styles.heroName}>No reliable station nearby</Text>
                <Text style={styles.reason}>{data.reason}. Try another spot or check back in a few minutes.</Text>
              </>
            )}
          </View>
        )}

        {data && (
          <>
            <Text style={styles.sectionTitle}>Reliability</Text>
            <Segmented
              options={RELIABILITY.map((r) => ({ label: r.label, value: r.lambda }))}
              value={lambda}
              onChange={setLambda}
            />
            <Text style={styles.hint}>
              {lambda === 5
                ? "Shorter walks, more risk of an empty station."
                : lambda === 20
                ? "Walks a bit further to be almost sure."
                : "Trades a little walking for a much safer station."}
            </Text>

            <Text style={styles.sectionTitle}>Other stations nearby</Text>
            {others.map((s) => {
              const note = stateNote(s, mode);
              const dim = s.state !== "ok";
              return (
                <View key={s.station_id} style={[styles.row, dim && styles.rowDim]}>
                  <View style={styles.rowTop}>
                    <Text style={styles.rowName} numberOfLines={1}>
                      {s.name}
                    </Text>
                    <Text style={styles.rowWalk}>{Math.round(s.walk_min)} min</Text>
                  </View>
                  <Text style={styles.rowMeta}>
                    {s.count_now ?? "?"} {noun}
                    {s.count_now === 1 ? "" : "s"} now
                    {s.p_success != null ? ` · ${Math.round(s.p_success * 100)}% on arrival` : ""}
                  </Text>
                  {s.p_success != null && <Dots p={s.p_success} size={7} />}
                  {note && <Text style={styles.rowNote}>{note}</Text>}
                </View>
              );
            })}

            <Text style={styles.footer}>
              Forecasts learned from Bike Share Toronto data ({data.model.trained_on_utc[0].slice(0, 10)} to{" "}
              {data.model.trained_on_utc[1].slice(0, 10)}). Live counts from the public feed. A forecast is a
              likelihood, not a guarantee.
            </Text>
          </>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  content: { paddingTop: 64, paddingHorizontal: 20, paddingBottom: 48 },
  brand: { fontSize: 34, fontWeight: "800", color: C.ink, letterSpacing: -0.5 },
  subtitle: { fontSize: 15, color: C.muted, marginTop: 2, marginBottom: 20 },

  segmented: { flexDirection: "row", backgroundColor: C.line, borderRadius: 12, padding: 3 },
  segment: { flex: 1, paddingVertical: 10, borderRadius: 9, alignItems: "center" },
  segmentActive: { backgroundColor: C.card },
  segmentText: { fontSize: 14, fontWeight: "600", color: C.muted },
  segmentTextActive: { color: C.ink },

  places: { marginTop: 14, marginBottom: 12, flexGrow: 0 },
  mapWrap: { height: 260, borderRadius: 20, overflow: "hidden", backgroundColor: C.line },
  map: { flex: 1 },
  chip: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: C.line,
    marginRight: 8,
    backgroundColor: C.card,
  },
  chipActive: { backgroundColor: C.ink, borderColor: C.ink },
  chipText: { color: C.ink, fontSize: 14 },
  chipTextActive: { color: "#FFFFFF", fontWeight: "600" },

  hero: { backgroundColor: C.card, borderRadius: 20, padding: 20, marginTop: 14 },
  heroLabel: { fontSize: 14, color: C.muted },
  heroName: { fontSize: 26, fontWeight: "800", color: C.ink, marginTop: 2, marginBottom: 6, lineHeight: 31 },
  heroWalk: { fontSize: 15, color: C.ink, marginBottom: 14 },
  heroChance: { fontSize: 16, fontWeight: "700", marginTop: 4 },
  reason: { fontSize: 14, color: C.muted, marginTop: 8, lineHeight: 20 },
  dots: { flexDirection: "row", flexWrap: "wrap", marginTop: 4 },

  sectionTitle: { fontSize: 17, fontWeight: "700", color: C.ink, marginTop: 26, marginBottom: 10 },
  hint: { fontSize: 13, color: C.muted, marginTop: 8 },

  row: { paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: C.line },
  rowDim: { opacity: 0.55 },
  rowTop: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline" },
  rowName: { fontSize: 15, fontWeight: "600", color: C.ink, flex: 1, marginRight: 12 },
  rowWalk: { fontSize: 14, color: C.ink, fontVariant: ["tabular-nums"] },
  rowMeta: { fontSize: 13, color: C.muted, marginTop: 2, marginBottom: 6 },
  rowNote: { fontSize: 13, color: C.stop, marginTop: 2 },

  errorBox: { backgroundColor: "#FBEAE7", borderRadius: 14, padding: 16, marginTop: 14 },
  errorText: { color: C.stop, fontSize: 14, lineHeight: 20 },
  retry: { marginTop: 10, alignSelf: "flex-start", paddingVertical: 6 },
  retryText: { color: C.ink, fontWeight: "700" },

  footer: { fontSize: 12, color: C.muted, marginTop: 28, lineHeight: 17 },

  youHalo: {
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: "rgba(10, 132, 255, 0.2)",
    alignItems: "center",
    justifyContent: "center",
  },
  youDot: {
    width: 16,
    height: 16,
    borderRadius: 8,
    backgroundColor: "#0A84FF",
    borderWidth: 3,
    borderColor: "#FFFFFF",
  },
});
