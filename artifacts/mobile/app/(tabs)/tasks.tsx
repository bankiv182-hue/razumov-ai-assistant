import { Feather } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import * as Haptics from "expo-haptics";
import React, { useState } from "react";
import {
  Alert,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { Card, EmptyState, ErrorBanner, Loading } from "@/components/UI";
import { Screen } from "@/components/Screen";
import { useColors } from "@/hooks/useColors";
import { Task } from "@/lib/api";
import { useDeleteTask, useTasks, useUpdateTask } from "@/lib/queries";

export default function TasksScreen() {
  const colors = useColors();
  const router = useRouter();
  const [includeDone, setIncludeDone] = useState(false);
  const tasks = useTasks(includeDone);
  const update = useUpdateTask();
  const del = useDeleteTask();

  const data = Array.isArray(tasks.data) ? tasks.data : [];

  return (
    <Screen
      title="Задачи"
      right={
        <Pressable
          onPress={() => router.push("/tasks/new")}
          style={[
            styles.addBtn,
            { backgroundColor: colors.primary },
          ]}
        >
          <Feather name="plus" size={20} color={colors.primaryForeground} />
        </Pressable>
      }
      refreshing={tasks.isFetching}
      onRefresh={() => tasks.refetch()}
    >
      <View style={styles.toggleRow}>
        <Toggle
          label="Активные"
          active={!includeDone}
          onPress={() => setIncludeDone(false)}
        />
        <Toggle
          label="Все"
          active={includeDone}
          onPress={() => setIncludeDone(true)}
        />
      </View>

      {tasks.error ? (
        <ErrorBanner
          message={(tasks.error as Error).message}
          onRetry={() => tasks.refetch()}
        />
      ) : null}

      {tasks.isLoading ? (
        <Loading />
      ) : data.length === 0 ? (
        <EmptyState
          icon="check-circle"
          title="Нет задач"
          subtitle="Добавьте задачу или попросите бота её создать"
        />
      ) : (
        data.map((t) => (
          <TaskRow
            key={t.id}
            task={t}
            onToggle={() => {
              if (Platform.OS !== "web")
                Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(
                  () => undefined,
                );
              update.mutate({
                id: t.id,
                data: { status: t.status === "done" ? "open" : "done" },
              });
            }}
            onDelete={() => {
              Alert.alert("Удалить задачу?", t.title, [
                { text: "Отмена", style: "cancel" },
                {
                  text: "Удалить",
                  style: "destructive",
                  onPress: () => del.mutate(t.id),
                },
              ]);
            }}
          />
        ))
      )}
    </Screen>
  );
}

function Toggle({
  label,
  active,
  onPress,
}: {
  label: string;
  active: boolean;
  onPress: () => void;
}) {
  const colors = useColors();
  return (
    <Pressable
      onPress={onPress}
      style={[
        styles.toggle,
        {
          backgroundColor: active ? colors.primary : colors.secondary,
        },
      ]}
    >
      <Text
        style={{
          color: active ? colors.primaryForeground : colors.foreground,
          fontFamily: "Inter_600SemiBold",
          fontSize: 13,
        }}
      >
        {label}
      </Text>
    </Pressable>
  );
}

function TaskRow({
  task,
  onToggle,
  onDelete,
}: {
  task: Task;
  onToggle: () => void;
  onDelete: () => void;
}) {
  const colors = useColors();
  const done = task.status === "done";
  const priority = task.priority;
  const priorityColor =
    priority === "high"
      ? colors.destructive
      : priority === "medium"
        ? colors.warning
        : colors.mutedForeground;

  return (
    <Card style={{ marginBottom: 8 }}>
      <View style={styles.taskRow}>
        <Pressable onPress={onToggle} hitSlop={10}>
          <View
            style={[
              styles.checkbox,
              {
                borderColor: done ? colors.success : colors.border,
                backgroundColor: done ? colors.success : "transparent",
              },
            ]}
          >
            {done ? (
              <Feather name="check" size={14} color={colors.primaryForeground} />
            ) : null}
          </View>
        </Pressable>
        <View style={{ flex: 1, marginLeft: 12 }}>
          <Text
            style={[
              styles.taskTitle,
              {
                color: done ? colors.mutedForeground : colors.foreground,
                textDecorationLine: done ? "line-through" : "none",
              },
            ]}
          >
            {task.title}
          </Text>
          {task.description ? (
            <Text
              style={[styles.taskDesc, { color: colors.mutedForeground }]}
              numberOfLines={2}
            >
              {task.description}
            </Text>
          ) : null}
          <View style={styles.taskMeta}>
            {priority ? (
              <View
                style={[
                  styles.tag,
                  { backgroundColor: priorityColor + "20" },
                ]}
              >
                <Text
                  style={{
                    color: priorityColor,
                    fontSize: 11,
                    fontFamily: "Inter_600SemiBold",
                  }}
                >
                  {priority.toUpperCase()}
                </Text>
              </View>
            ) : null}
            {task.due_at ? (
              <Text
                style={{
                  color: colors.mutedForeground,
                  fontSize: 12,
                  fontFamily: "Inter_500Medium",
                }}
              >
                {formatDate(task.due_at)}
              </Text>
            ) : null}
            {task.source ? (
              <Text
                style={{
                  color: colors.mutedForeground,
                  fontSize: 12,
                  fontFamily: "Inter_500Medium",
                }}
              >
                · {task.source}
              </Text>
            ) : null}
          </View>
        </View>
        <Pressable onPress={onDelete} hitSlop={10} style={{ padding: 4 }}>
          <Feather name="trash-2" size={16} color={colors.mutedForeground} />
        </Pressable>
      </View>
    </Card>
  );
}

function formatDate(s: string): string {
  try {
    const d = new Date(s);
    if (isNaN(d.getTime())) return s;
    return d.toLocaleDateString("ru-RU", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return s;
  }
}

const styles = StyleSheet.create({
  addBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  toggleRow: {
    flexDirection: "row",
    gap: 8,
    marginBottom: 12,
  },
  toggle: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 16,
  },
  taskRow: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  checkbox: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 2,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 2,
  },
  taskTitle: {
    fontSize: 15,
    fontFamily: "Inter_600SemiBold",
  },
  taskDesc: {
    fontSize: 13,
    fontFamily: "Inter_400Regular",
    marginTop: 4,
    lineHeight: 18,
  },
  taskMeta: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    marginTop: 8,
  },
  tag: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
  },
});
