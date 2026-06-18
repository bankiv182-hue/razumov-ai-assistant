import { Feather } from "@expo/vector-icons";
import * as Haptics from "expo-haptics";
import React from "react";
import { ActivityIndicator, Alert, Platform, Pressable, StyleSheet, Text, View } from "react-native";

import {
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Loading,
} from "@/components/UI";
import { Screen } from "@/components/Screen";
import { useColors } from "@/hooks/useColors";
import {
  useConfirmSuggestion,
  useRejectSuggestion,
  useSuggestions,
} from "@/lib/queries";

export default function ReviewScreen() {
  const colors = useColors();
  const suggestions = useSuggestions();
  const confirm = useConfirmSuggestion();
  const reject = useRejectSuggestion();
  const [busyId, setBusyId] = React.useState<number | null>(null);

  const data = Array.isArray(suggestions.data) ? suggestions.data : [];

  const haptic = () => {
    if (Platform.OS !== "web")
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(
        () => undefined,
      );
  };

  const handleConfirm = (id: number) => {
    if (busyId !== null) return;
    haptic();
    setBusyId(id);
    confirm.mutate(id, {
      onError: (e) => Alert.alert("Не удалось принять", (e as Error).message),
      onSettled: () => setBusyId(null),
    });
  };

  const handleReject = (id: number) => {
    if (busyId !== null) return;
    haptic();
    setBusyId(id);
    reject.mutate(id, {
      onError: (e) => Alert.alert("Не удалось отклонить", (e as Error).message),
      onSettled: () => setBusyId(null),
    });
  };

  return (
    <Screen
      title="AI-предложения"
      subtitle={`${data.length} ожидают рассмотрения`}
      refreshing={suggestions.isFetching}
      onRefresh={() => suggestions.refetch()}
    >
      {suggestions.error ? (
        <ErrorBanner
          message={(suggestions.error as Error).message}
          onRetry={() => suggestions.refetch()}
        />
      ) : null}

      {suggestions.isLoading ? (
        <Loading />
      ) : data.length === 0 ? (
        <EmptyState
          icon="check-circle"
          title="Всё разобрано"
          subtitle="Новые предложения появятся, когда AI обработает входящие сообщения"
        />
      ) : (
        data.map((s) => (
          <Card key={s.id} style={{ marginBottom: 12 }}>
            <View style={styles.head}>
              <View
                style={[
                  styles.typeIcon,
                  { backgroundColor: colors.accent + "20" },
                ]}
              >
                <Feather name={iconFor(s.suggestion_type)} size={16} color={colors.accent} />
              </View>
              <Text
                style={{
                  color: colors.mutedForeground,
                  fontFamily: "Inter_600SemiBold",
                  fontSize: 12,
                  letterSpacing: 0.3,
                }}
              >
                {(s.suggestion_type || "AI").toUpperCase()}
                {s.source ? ` · ${s.source}` : ""}
              </Text>
            </View>
            <Text style={[styles.title, { color: colors.foreground }]}>
              {s.title}
            </Text>
            {s.description ? (
              <Text style={[styles.desc, { color: colors.mutedForeground }]}>
                {s.description}
              </Text>
            ) : null}
            <View style={styles.actions}>
              <Pressable
                onPress={() => handleReject(s.id)}
                disabled={busyId !== null}
                style={({ pressed }) => [
                  styles.actionBtn,
                  {
                    backgroundColor: colors.secondary,
                    opacity: busyId !== null ? 0.5 : pressed ? 0.7 : 1,
                  },
                ]}
              >
                {busyId === s.id && reject.isPending ? (
                  <ActivityIndicator size="small" color={colors.foreground} />
                ) : (
                  <>
                    <Feather name="x" size={18} color={colors.foreground} />
                    <Text
                      style={{
                        color: colors.foreground,
                        fontFamily: "Inter_600SemiBold",
                        marginLeft: 6,
                      }}
                    >
                      Отклонить
                    </Text>
                  </>
                )}
              </Pressable>
              <View style={{ flex: 1 }}>
                <Button
                  title="Принять"
                  icon="check"
                  onPress={() => handleConfirm(s.id)}
                  loading={busyId === s.id && confirm.isPending}
                  disabled={busyId !== null && busyId !== s.id}
                />
              </View>
            </View>
          </Card>
        ))
      )}
    </Screen>
  );
}

function iconFor(
  type: string | null | undefined,
): React.ComponentProps<typeof Feather>["name"] {
  switch (type) {
    case "task":
      return "check-square";
    case "event":
      return "calendar";
    case "note":
      return "file-text";
    case "reply":
      return "message-circle";
    default:
      return "zap";
  }
}

const styles = StyleSheet.create({
  head: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 10,
    gap: 8,
  },
  typeIcon: {
    width: 28,
    height: 28,
    borderRadius: 14,
    alignItems: "center",
    justifyContent: "center",
  },
  title: {
    fontSize: 16,
    fontFamily: "Inter_600SemiBold",
    marginBottom: 6,
  },
  desc: {
    fontSize: 14,
    fontFamily: "Inter_400Regular",
    lineHeight: 20,
    marginBottom: 14,
  },
  actions: {
    flexDirection: "row",
    gap: 8,
  },
  actionBtn: {
    paddingHorizontal: 14,
    paddingVertical: 14,
    borderRadius: 12,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
});
