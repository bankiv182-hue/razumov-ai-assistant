import { Feather } from "@expo/vector-icons";
import { Stack, useRouter } from "expo-router";
import * as Haptics from "expo-haptics";
import React from "react";
import {
  Alert,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Card, EmptyState, ErrorBanner, Loading } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useDeleteHabit, useHabits, useUpdateHabit } from "@/lib/queries";

export default function HabitsScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const habits = useHabits();
  const update = useUpdateHabit();
  const del = useDeleteHabit();

  const data = Array.isArray(habits.data) ? habits.data : [];

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <Stack.Screen
        options={{
          headerRight: () => (
            <Pressable
              onPress={() => router.push("/habits/new")}
              hitSlop={10}
            >
              <Feather name="plus" size={22} color={colors.primary} />
            </Pressable>
          ),
        }}
      />
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
      >
        {habits.error ? (
          <ErrorBanner
            message={(habits.error as Error).message}
            onRetry={() => habits.refetch()}
          />
        ) : null}
        {habits.isLoading ? (
          <Loading />
        ) : data.length === 0 ? (
          <EmptyState
            icon="repeat"
            title="Нет привычек"
            subtitle="Добавьте привычку, чтобы отслеживать серии и прогресс"
          />
        ) : (
          data.map((h) => {
            const completed = h.completed_today;
            return (
              <Card key={h.id} style={{ marginBottom: 8 }}>
                <View style={styles.row}>
                  <Pressable
                    onPress={() => {
                      if (Platform.OS !== "web")
                        Haptics.impactAsync(
                          Haptics.ImpactFeedbackStyle.Medium,
                        ).catch(() => undefined);
                      update.mutate({
                        id: h.id,
                        data: { completed_today: !completed },
                      });
                    }}
                    style={[
                      styles.check,
                      {
                        backgroundColor: completed
                          ? colors.success
                          : "transparent",
                        borderColor: completed ? colors.success : colors.border,
                      },
                    ]}
                  >
                    {completed ? (
                      <Feather
                        name="check"
                        size={16}
                        color={colors.primaryForeground}
                      />
                    ) : null}
                  </Pressable>
                  <View style={{ flex: 1, marginLeft: 12 }}>
                    <Text
                      style={[
                        styles.title,
                        { color: colors.foreground },
                      ]}
                    >
                      {h.title}
                    </Text>
                    {h.description ? (
                      <Text
                        style={{
                          color: colors.mutedForeground,
                          fontSize: 13,
                          fontFamily: "Inter_400Regular",
                          marginTop: 2,
                        }}
                        numberOfLines={2}
                      >
                        {h.description}
                      </Text>
                    ) : null}
                    <View style={styles.meta}>
                      <Feather
                        name="zap"
                        size={12}
                        color={colors.warning}
                      />
                      <Text
                        style={{
                          color: colors.mutedForeground,
                          fontSize: 12,
                          fontFamily: "Inter_500Medium",
                          marginLeft: 4,
                        }}
                      >
                        {h.streak || 0} дней подряд
                      </Text>
                    </View>
                  </View>
                  <Pressable
                    onPress={() =>
                      Alert.alert("Удалить?", h.title, [
                        { text: "Отмена", style: "cancel" },
                        {
                          text: "Удалить",
                          style: "destructive",
                          onPress: () => del.mutate(h.id),
                        },
                      ])
                    }
                    hitSlop={10}
                    style={{ padding: 4 }}
                  >
                    <Feather
                      name="trash-2"
                      size={16}
                      color={colors.mutedForeground}
                    />
                  </Pressable>
                </View>
              </Card>
            );
          })
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  row: { flexDirection: "row", alignItems: "center" },
  check: {
    width: 28,
    height: 28,
    borderRadius: 14,
    borderWidth: 2,
    alignItems: "center",
    justifyContent: "center",
  },
  title: { fontSize: 15, fontFamily: "Inter_600SemiBold" },
  meta: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: 6,
  },
});
