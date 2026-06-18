import { Feather } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { Card, EmptyState, ErrorBanner, Loading } from "@/components/UI";
import { Screen } from "@/components/Screen";
import { useColors } from "@/hooks/useColors";
import { useNotes } from "@/lib/queries";

export default function NotesScreen() {
  const colors = useColors();
  const router = useRouter();
  const notes = useNotes();
  const data = Array.isArray(notes.data) ? notes.data : [];

  return (
    <Screen
      title="Заметки"
      right={
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Pressable
            onPress={() => router.push("/search")}
            style={[
              styles.iconBtn,
              { backgroundColor: colors.secondary },
            ]}
          >
            <Feather name="search" size={18} color={colors.foreground} />
          </Pressable>
          <Pressable
            onPress={() => router.push("/notes/new")}
            style={[styles.iconBtn, { backgroundColor: colors.primary }]}
          >
            <Feather name="plus" size={20} color={colors.primaryForeground} />
          </Pressable>
        </View>
      }
      refreshing={notes.isFetching}
      onRefresh={() => notes.refetch()}
    >
      {notes.error ? (
        <ErrorBanner
          message={(notes.error as Error).message}
          onRetry={() => notes.refetch()}
        />
      ) : null}

      {notes.isLoading ? (
        <Loading />
      ) : data.length === 0 ? (
        <EmptyState
          icon="file-text"
          title="Нет заметок"
          subtitle="Создайте свою первую заметку или используйте поиск по существующим"
        />
      ) : (
        data.map((n) => (
          <Card
            key={n.id}
            style={{ marginBottom: 8 }}
            onPress={() => router.push(`/notes/${n.id}`)}
          >
            <View style={styles.noteRow}>
              <View style={{ flex: 1 }}>
                <Text
                  style={[styles.noteTitle, { color: colors.foreground }]}
                  numberOfLines={1}
                >
                  {n.title || "Без названия"}
                </Text>
                <Text
                  style={[
                    styles.noteContent,
                    { color: colors.mutedForeground },
                  ]}
                  numberOfLines={2}
                >
                  {n.ai_summary || n.content}
                </Text>
                <View style={styles.tagsRow}>
                  {n.ai_category ? (
                    <View
                      style={[
                        styles.tag,
                        { backgroundColor: colors.primary + "15" },
                      ]}
                    >
                      <Text
                        style={{
                          color: colors.primary,
                          fontSize: 11,
                          fontFamily: "Inter_600SemiBold",
                        }}
                      >
                        {n.ai_category}
                      </Text>
                    </View>
                  ) : null}
                  {(n.ai_tags || []).slice(0, 3).map((t) => (
                    <View
                      key={t}
                      style={[
                        styles.tag,
                        { backgroundColor: colors.secondary },
                      ]}
                    >
                      <Text
                        style={{
                          color: colors.mutedForeground,
                          fontSize: 11,
                          fontFamily: "Inter_500Medium",
                        }}
                      >
                        #{t}
                      </Text>
                    </View>
                  ))}
                </View>
              </View>
              <Feather
                name="chevron-right"
                size={18}
                color={colors.mutedForeground}
              />
            </View>
          </Card>
        ))
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  iconBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  noteRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  noteTitle: {
    fontSize: 16,
    fontFamily: "Inter_600SemiBold",
    marginBottom: 4,
  },
  noteContent: {
    fontSize: 13,
    fontFamily: "Inter_400Regular",
    lineHeight: 18,
  },
  tagsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
    marginTop: 8,
  },
  tag: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
  },
});
