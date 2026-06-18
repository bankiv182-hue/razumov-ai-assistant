import { Feather } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { Card, ErrorBanner, Loading, Section, Stat } from "@/components/UI";
import { Screen } from "@/components/Screen";
import { useColors } from "@/hooks/useColors";
import {
  useDashboard,
  usePlanToday,
  useStrategy,
  useSuggestions,
} from "@/lib/queries";

const HELLO = (() => {
  const h = new Date().getHours();
  if (h < 6) return "Доброй ночи";
  if (h < 12) return "Доброе утро";
  if (h < 18) return "Добрый день";
  return "Добрый вечер";
})();

export default function DashboardScreen() {
  const colors = useColors();
  const router = useRouter();
  const dashboard = useDashboard();
  const plan = usePlanToday();
  const strategy = useStrategy();
  const suggestions = useSuggestions();

  const refreshing =
    dashboard.isFetching ||
    plan.isFetching ||
    strategy.isFetching ||
    suggestions.isFetching;

  const onRefresh = () => {
    dashboard.refetch();
    plan.refetch();
    strategy.refetch();
    suggestions.refetch();
  };

  const summary = dashboard.data || {};
  const planText = plan.data?.text || formatPlan(plan.data);
  const strategyText = strategy.data?.text;
  const pendingCount = Array.isArray(suggestions.data) ? suggestions.data.length : 0;

  return (
    <Screen
      title={HELLO}
      subtitle={new Date().toLocaleDateString("ru-RU", {
        weekday: "long",
        day: "numeric",
        month: "long",
      })}
      refreshing={refreshing}
      onRefresh={onRefresh}
    >
      {dashboard.error ? (
        <ErrorBanner
          message={(dashboard.error as Error).message}
          onRetry={onRefresh}
        />
      ) : null}

      <View style={styles.statsRow}>
        <Stat
          icon="check-circle"
          label="Сделано"
          value={Number(summary.tasks_done_today) || 0}
          color={colors.success}
        />
        <View style={{ width: 8 }} />
        <Stat
          icon="alert-triangle"
          label="Просрочено"
          value={Number(summary.tasks_overdue) || 0}
          color={colors.destructive}
        />
        <View style={{ width: 8 }} />
        <Stat
          icon="zap"
          label="AI"
          value={pendingCount}
          color={colors.accent}
        />
      </View>

      <Section
        title="План на сегодня"
        action={
          <Feather
            name="refresh-cw"
            size={16}
            color={colors.mutedForeground}
            onPress={() => plan.refetch()}
          />
        }
      >
        <Card>
          {plan.isLoading ? (
            <Loading />
          ) : planText ? (
            <Text style={[styles.body, { color: colors.foreground }]}>
              {planText}
            </Text>
          ) : (
            <Text
              style={[styles.body, { color: colors.mutedForeground }]}
            >
              План пока не сгенерирован. Потяните вниз для обновления.
            </Text>
          )}
        </Card>
      </Section>

      <Section title="Стратегия">
        <Card>
          {strategy.isLoading ? (
            <Loading />
          ) : strategyText ? (
            <Text style={[styles.body, { color: colors.foreground }]}>
              {strategyText}
            </Text>
          ) : (
            <Text
              style={[styles.body, { color: colors.mutedForeground }]}
            >
              Стратегия не задана. Используйте /strategy в боте.
            </Text>
          )}
        </Card>
      </Section>

      <Section title="Быстрые действия">
        <View style={styles.quickRow}>
          <QuickAction
            icon="check-square"
            label="Задача"
            onPress={() => router.push("/tasks/new")}
          />
          <QuickAction
            icon="edit-3"
            label="Заметка"
            onPress={() => router.push("/notes/new")}
          />
          <QuickAction
            icon="search"
            label="Поиск"
            onPress={() => router.push("/search")}
          />
          <QuickAction
            icon="bar-chart-2"
            label="Аналитика"
            onPress={() => router.push("/analytics")}
          />
        </View>
      </Section>
    </Screen>
  );
}

function formatPlan(p: ReturnType<typeof usePlanToday>["data"]): string | null {
  if (!p) return null;
  const parts: string[] = [];
  if (p.morning?.length) parts.push("Утро:\n• " + p.morning.join("\n• "));
  if (p.afternoon?.length) parts.push("День:\n• " + p.afternoon.join("\n• "));
  if (p.evening?.length) parts.push("Вечер:\n• " + p.evening.join("\n• "));
  if (p.focus) parts.push("Фокус: " + p.focus);
  return parts.length ? parts.join("\n\n") : null;
}

function QuickAction({
  icon,
  label,
  onPress,
}: {
  icon: React.ComponentProps<typeof Feather>["name"];
  label: string;
  onPress: () => void;
}) {
  const colors = useColors();
  return (
    <Card style={styles.quick} onPress={onPress}>
      <View
        style={[
          styles.quickIcon,
          { backgroundColor: colors.primary + "15" },
        ]}
      >
        <Feather name={icon} size={20} color={colors.primary} />
      </View>
      <Text
        style={{
          color: colors.foreground,
          fontFamily: "Inter_600SemiBold",
          fontSize: 13,
          marginTop: 8,
        }}
      >
        {label}
      </Text>
    </Card>
  );
}

const styles = StyleSheet.create({
  statsRow: {
    flexDirection: "row",
    marginBottom: 24,
  },
  body: {
    fontSize: 15,
    fontFamily: "Inter_400Regular",
    lineHeight: 22,
  },
  quickRow: {
    flexDirection: "row",
    gap: 8,
  },
  quick: {
    flex: 1,
    alignItems: "flex-start",
    padding: 12,
  },
  quickIcon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
});
