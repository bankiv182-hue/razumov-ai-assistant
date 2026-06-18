import { Feather } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React, { useState } from "react";
import {
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Card, EmptyState, ErrorBanner, Loading } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useSearchNotes } from "@/lib/queries";

export default function SearchScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const search = useSearchNotes(query);

  const submit = () => setQuery(text.trim());

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <View
        style={[
          styles.searchBar,
          {
            backgroundColor: colors.card,
            borderColor: colors.border,
            marginTop: Platform.OS === "web" ? 16 : 12,
          },
        ]}
      >
        <Feather name="search" size={18} color={colors.mutedForeground} />
        <TextInput
          value={text}
          onChangeText={setText}
          onSubmitEditing={submit}
          autoFocus
          placeholder="Семантический поиск по заметкам..."
          placeholderTextColor={colors.mutedForeground}
          style={[styles.input, { color: colors.foreground }]}
          returnKeyType="search"
        />
        {text ? (
          <Pressable onPress={() => { setText(""); setQuery(""); }}>
            <Feather name="x-circle" size={18} color={colors.mutedForeground} />
          </Pressable>
        ) : null}
      </View>
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
        keyboardShouldPersistTaps="handled"
      >
        {!query ? (
          <EmptyState
            icon="search"
            title="AI-поиск по заметкам"
            subtitle="Введите запрос — найдём по смыслу, а не по словам"
          />
        ) : search.isLoading ? (
          <Loading />
        ) : search.error ? (
          <ErrorBanner
            message={(search.error as Error).message}
            onRetry={() => search.refetch()}
          />
        ) : (search.data?.length || 0) === 0 ? (
          <EmptyState icon="inbox" title="Ничего не найдено" subtitle={`По запросу "${query}"`} />
        ) : (
          search.data?.map((n) => (
            <Card
              key={n.id}
              style={{ marginBottom: 8 }}
              onPress={() => router.push(`/notes/${n.id}`)}
            >
              <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }} numberOfLines={1}>
                {n.title || "Без названия"}
              </Text>
              <Text
                style={{ color: colors.mutedForeground, fontFamily: "Inter_400Regular", fontSize: 13, marginTop: 4, lineHeight: 18 }}
                numberOfLines={3}
              >
                {n.ai_summary || n.content}
              </Text>
            </Card>
          ))
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  searchBar: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderRadius: 12,
    borderWidth: 1,
    marginHorizontal: 16,
    gap: 10,
  },
  input: {
    flex: 1,
    fontSize: 15,
    fontFamily: "Inter_500Medium",
    padding: 0,
  },
});
