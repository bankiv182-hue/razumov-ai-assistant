import { Feather } from "@expo/vector-icons";
import { Stack, useLocalSearchParams, useRouter } from "expo-router";
import React from "react";
import { Alert, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { Card, ErrorBanner, Loading } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useDeleteNote, useNote } from "@/lib/queries";

export default function NoteDetailScreen() {
  const colors = useColors();
  const router = useRouter();
  const params = useLocalSearchParams<{ id: string }>();
  const id = params.id ? Number(params.id) : null;
  const note = useNote(id);
  const del = useDeleteNote();

  const onDelete = () => {
    if (!id) return;
    Alert.alert("Удалить заметку?", undefined, [
      { text: "Отмена", style: "cancel" },
      {
        text: "Удалить",
        style: "destructive",
        onPress: async () => {
          await del.mutateAsync(id);
          router.back();
        },
      },
    ]);
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <Stack.Screen
        options={{
          title: note.data?.title || "Заметка",
          headerRight: () => (
            <Pressable onPress={onDelete} hitSlop={10}>
              <Feather name="trash-2" size={20} color={colors.destructive} />
            </Pressable>
          ),
        }}
      />
      <ScrollView contentContainerStyle={{ padding: 16 }}>
        {note.isLoading ? <Loading /> : null}
        {note.error ? (
          <ErrorBanner
            message={(note.error as Error).message}
            onRetry={() => note.refetch()}
          />
        ) : null}
        {note.data ? (
          <>
            <Text style={[styles.title, { color: colors.foreground }]}>
              {note.data.title}
            </Text>
            {note.data.ai_category || note.data.ai_tags?.length ? (
              <View style={styles.tags}>
                {note.data.ai_category ? (
                  <View
                    style={[
                      styles.tag,
                      { backgroundColor: colors.primary + "15" },
                    ]}
                  >
                    <Text style={{ color: colors.primary, fontFamily: "Inter_600SemiBold", fontSize: 12 }}>
                      {note.data.ai_category}
                    </Text>
                  </View>
                ) : null}
                {(note.data.ai_tags || []).map((t) => (
                  <View
                    key={t}
                    style={[
                      styles.tag,
                      { backgroundColor: colors.secondary },
                    ]}
                  >
                    <Text style={{ color: colors.mutedForeground, fontFamily: "Inter_500Medium", fontSize: 12 }}>
                      #{t}
                    </Text>
                  </View>
                ))}
              </View>
            ) : null}
            {note.data.ai_summary ? (
              <Card style={{ marginTop: 16 }}>
                <Text
                  style={{
                    color: colors.mutedForeground,
                    fontFamily: "Inter_600SemiBold",
                    fontSize: 12,
                    letterSpacing: 0.4,
                    marginBottom: 6,
                  }}
                >
                  AI-РЕЗЮМЕ
                </Text>
                <Text style={{ color: colors.foreground, fontSize: 14, lineHeight: 20, fontFamily: "Inter_400Regular" }}>
                  {note.data.ai_summary}
                </Text>
              </Card>
            ) : null}
            <Text style={[styles.body, { color: colors.foreground }]}>
              {note.data.content}
            </Text>
          </>
        ) : null}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  title: {
    fontSize: 24,
    fontFamily: "Inter_700Bold",
    marginBottom: 12,
  },
  tags: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  tag: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 8,
  },
  body: {
    fontSize: 16,
    fontFamily: "Inter_400Regular",
    lineHeight: 24,
    marginTop: 20,
  },
});
