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

import { Card, ErrorBanner, Loading, Section, Stat } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useAnalytics } from "@/lib/queries";

export default function AnalyticsScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const a = useAnalytics();
  const data = a.data || {};

  const score = Number(data.productivity_score) || 0;

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
        refreshControl={
          <RefreshControl
            refreshing={a.isFetching}
            onRefresh={() => a.refetch()}
            tintColor={colors.primary}
          />
        }
      >
        {a.error ? (
          <ErrorBanner
            message={(a.error as Error).message}
            onRetry={() => a.refetch()}
          />
        ) : null}
        {a.isLoading ? <Loading /> : null}

        <Card style={{ marginBottom: 16, alignItems: "center", padding: 24 }}>
          <Text
            style={{
              color: colors.mutedForeground,
              fontFamily: "Inter_600SemiBold",
              fontSize: 12,
              letterSpacing: 0.4,
              marginBottom: 8,
            }}
          >
            ИНДЕКС ПРОДУКТИВНОСТИ
          </Text>
          <Text
            style={{
              fontFamily: "Inter_700Bold",
              fontSize: 56,
              color: scoreColor(score, colors),
              letterSpacing: -1,
            }}
          >
            {score}
          </Text>
          <View style={[styles.bar, { backgroundColor: colors.secondary }]}>
            <View
              style={[
                styles.fill,
                {
                  width: `${Math.min(100, score)}%`,
                  backgroundColor: scoreColor(score, colors),
                },
              ]}
            />
          </View>
        </Card>

        <Section title="За неделю">
          <View style={{ flexDirection: "row", gap: 8 }}>
            <Stat
              icon="check-circle"
              label="Задач"
              value={Number(data.tasks_completed_week) || 0}
              color={colors.success}
            />
            <Stat
              icon="file-text"
              label="Заметок"
              value={Number(data.notes_created_week) || 0}
              color={colors.primary}
            />
          </View>
        </Section>

        <Section title="За месяц">
          <View style={{ flexDirection: "row", gap: 8 }}>
            <Stat
              icon="check-square"
              label="Задач"
              value={Number(data.tasks_completed_month) || 0}
              color={colors.accent}
            />
            <Stat
              icon="repeat"
              label="Серия"
              value={Number(data.habits_streak_avg) || 0}
              color={colors.warning}
            />
          </View>
        </Section>
      </ScrollView>
    </View>
  );
}

function scoreColor(s: number, colors: ReturnType<typeof useColors>): string {
  if (s >= 70) return colors.success;
  if (s >= 40) return colors.warning;
  return colors.destructive;
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  bar: {
    width: "100%",
    height: 6,
    borderRadius: 3,
    marginTop: 16,
    overflow: "hidden",
  },
  fill: { height: "100%", borderRadius: 3 },
});
