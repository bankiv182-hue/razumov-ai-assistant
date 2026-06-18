import { Feather } from "@expo/vector-icons";
import React from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Card, EmptyState, ErrorBanner, Loading } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useCalendarInsights } from "@/lib/queries";

export default function CalendarScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const cal = useCalendarInsights();
  const events = cal.data?.events || [];
  const insights = cal.data?.insights;

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{
          padding: 16,
          paddingBottom: insets.bottom + 24,
        }}
        refreshControl={
          <RefreshControl
            refreshing={cal.isFetching}
            onRefresh={() => cal.refetch()}
            tintColor={colors.primary}
          />
        }
      >
        {cal.error ? (
          <ErrorBanner
            message={(cal.error as Error).message}
            onRetry={() => cal.refetch()}
          />
        ) : null}
        {cal.isLoading ? <Loading /> : null}
        {insights ? (
          <Card style={{ marginBottom: 16 }}>
            <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 8 }}>
              <Feather name="zap" size={16} color={colors.accent} />
              <Text
                style={{
                  marginLeft: 8,
                  color: colors.mutedForeground,
                  fontFamily: "Inter_600SemiBold",
                  fontSize: 12,
                  letterSpacing: 0.4,
                }}
              >
                AI-АНАЛИЗ
              </Text>
            </View>
            <Text style={{ color: colors.foreground, fontSize: 14, lineHeight: 20, fontFamily: "Inter_400Regular" }}>
              {insights}
            </Text>
          </Card>
        ) : null}
        {!cal.isLoading && events.length === 0 ? (
          <EmptyState
            icon="calendar"
            title="Нет событий"
            subtitle="Подключите Google Calendar в настройках бота"
          />
        ) : (
          events.map((ev, i) => (
            <Card key={`${ev.title}-${i}`} style={{ marginBottom: 8 }}>
              <View style={styles.eventRow}>
                <View style={[styles.timeCol, { backgroundColor: colors.primary + "15" }]}>
                  <Text style={{ color: colors.primary, fontFamily: "Inter_700Bold", fontSize: 14 }}>
                    {formatTime(ev.start)}
                  </Text>
                  {ev.end ? (
                    <Text style={{ color: colors.mutedForeground, fontSize: 11, fontFamily: "Inter_500Medium" }}>
                      {formatTime(ev.end)}
                    </Text>
                  ) : null}
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }}>
                    {ev.title}
                  </Text>
                  {ev.location ? (
                    <View style={{ flexDirection: "row", alignItems: "center", marginTop: 4 }}>
                      <Feather name="map-pin" size={12} color={colors.mutedForeground} />
                      <Text style={{ color: colors.mutedForeground, fontSize: 12, fontFamily: "Inter_400Regular", marginLeft: 4 }}>
                        {ev.location}
                      </Text>
                    </View>
                  ) : null}
                </View>
              </View>
            </Card>
          ))
        )}
      </ScrollView>
    </View>
  );
}

function formatTime(s?: string): string {
  if (!s) return "—";
  try {
    const d = new Date(s);
    if (isNaN(d.getTime())) return s.slice(11, 16) || s;
    return d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return s;
  }
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  eventRow: { flexDirection: "row", alignItems: "center" },
  timeCol: {
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 10,
    marginRight: 12,
    minWidth: 60,
    alignItems: "center",
  },
});
