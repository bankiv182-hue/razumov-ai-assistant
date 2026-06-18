import React from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Card, ErrorBanner, Loading, Section } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { usePlanToday, useStrategy } from "@/lib/queries";

export default function BriefsScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const plan = usePlanToday();
  const strategy = useStrategy();

  const onRefresh = () => {
    plan.refetch();
    strategy.refetch();
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
        refreshControl={
          <RefreshControl
            refreshing={plan.isFetching || strategy.isFetching}
            onRefresh={onRefresh}
            tintColor={colors.primary}
          />
        }
      >
        {plan.error ? (
          <ErrorBanner
            message={(plan.error as Error).message}
            onRetry={onRefresh}
          />
        ) : null}

        <Section title="Утренний брифинг">
          <Card>
            {plan.isLoading ? (
              <Loading />
            ) : (
              <BriefBlock plan={plan.data} />
            )}
          </Card>
        </Section>

        <Section title="Стратегия">
          <Card>
            {strategy.isLoading ? (
              <Loading />
            ) : (
              <Text
                style={{
                  color: strategy.data?.text ? colors.foreground : colors.mutedForeground,
                  fontFamily: "Inter_400Regular",
                  fontSize: 15,
                  lineHeight: 22,
                }}
              >
                {strategy.data?.text || "Стратегия не задана. Используйте /strategy в боте."}
              </Text>
            )}
          </Card>
        </Section>
      </ScrollView>
    </View>
  );
}

function BriefBlock({ plan }: { plan: ReturnType<typeof usePlanToday>["data"] }) {
  const colors = useColors();
  if (!plan) {
    return (
      <Text style={{ color: colors.mutedForeground, fontSize: 14 }}>
        Брифинг ещё не сгенерирован.
      </Text>
    );
  }
  if (plan.text) {
    return (
      <Text
        style={{
          color: colors.foreground,
          fontFamily: "Inter_400Regular",
          fontSize: 15,
          lineHeight: 22,
        }}
      >
        {plan.text}
      </Text>
    );
  }
  return (
    <View style={{ gap: 16 }}>
      {plan.focus ? (
        <Block label="Фокус дня" text={plan.focus} accent={colors.accent} />
      ) : null}
      {plan.morning?.length ? <ListBlock title="Утро" items={plan.morning} /> : null}
      {plan.afternoon?.length ? <ListBlock title="День" items={plan.afternoon} /> : null}
      {plan.evening?.length ? <ListBlock title="Вечер" items={plan.evening} /> : null}
    </View>
  );
}

function Block({ label, text, accent }: { label: string; text: string; accent: string }) {
  const colors = useColors();
  return (
    <View>
      <Text
        style={{
          color: accent,
          fontFamily: "Inter_700Bold",
          fontSize: 12,
          letterSpacing: 0.4,
          marginBottom: 4,
        }}
      >
        {label.toUpperCase()}
      </Text>
      <Text style={{ color: colors.foreground, fontFamily: "Inter_500Medium", fontSize: 15, lineHeight: 22 }}>
        {text}
      </Text>
    </View>
  );
}

function ListBlock({ title, items }: { title: string; items: string[] }) {
  const colors = useColors();
  return (
    <View>
      <Text
        style={{
          color: colors.mutedForeground,
          fontFamily: "Inter_700Bold",
          fontSize: 12,
          letterSpacing: 0.4,
          marginBottom: 6,
        }}
      >
        {title.toUpperCase()}
      </Text>
      {items.map((it, i) => (
        <View key={i} style={{ flexDirection: "row", marginBottom: 4 }}>
          <Text style={{ color: colors.primary, marginRight: 8 }}>•</Text>
          <Text style={{ color: colors.foreground, flex: 1, fontFamily: "Inter_400Regular", fontSize: 14, lineHeight: 20 }}>
            {it}
          </Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({ container: { flex: 1 } });
