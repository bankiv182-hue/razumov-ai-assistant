import React from "react";
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { useColors } from "@/hooks/useColors";
import type { ProofreadFieldResult } from "@/lib/proofread";

const FIELD_LABELS: Record<string, string> = {
  title: "Заголовок",
  description: "Описание",
  content: "Содержание",
  name: "Название",
};

export function ProofreadModal({
  visible,
  fields,
  loading,
  onUseCorrected,
  onUseOriginal,
}: {
  visible: boolean;
  fields: Record<string, ProofreadFieldResult>;
  loading?: boolean;
  onUseCorrected: () => void;
  onUseOriginal: () => void;
}) {
  const colors = useColors();
  const changed = Object.entries(fields).filter(([, v]) => v.changed);

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={onUseOriginal}
    >
      <View style={styles.backdrop}>
        <View
          style={[
            styles.card,
            { backgroundColor: colors.card, borderRadius: colors.radius },
          ]}
        >
          <Text style={[styles.title, { color: colors.foreground }]}>
            Сохранить с исправлениями?
          </Text>
          <Text style={[styles.subtitle, { color: colors.mutedForeground }]}>
            Я нашёл опечатки. Выберите вариант — оригинал останется, если откажетесь.
          </Text>
          <ScrollView
            style={{ maxHeight: 320, marginVertical: 12 }}
            contentContainerStyle={{ gap: 12 }}
          >
            {changed.map(([key, val]) => (
              <View key={key}>
                <Text style={[styles.fieldLabel, { color: colors.mutedForeground }]}>
                  {FIELD_LABELS[key] || key}
                </Text>
                <Text style={[styles.was, { color: colors.mutedForeground }]}>
                  Было: {val.original}
                </Text>
                <Text style={[styles.now, { color: colors.foreground }]}>
                  Станет: {val.corrected}
                </Text>
              </View>
            ))}
          </ScrollView>
          <View style={styles.actions}>
            <Pressable
              onPress={onUseOriginal}
              disabled={loading}
              style={[
                styles.btn,
                {
                  backgroundColor: colors.secondary,
                  borderRadius: colors.radius,
                  opacity: loading ? 0.6 : 1,
                },
              ]}
            >
              <Text style={[styles.btnText, { color: colors.foreground }]}>
                Нет, оригинал
              </Text>
            </Pressable>
            <Pressable
              onPress={onUseCorrected}
              disabled={loading}
              style={[
                styles.btn,
                {
                  backgroundColor: colors.primary,
                  borderRadius: colors.radius,
                  opacity: loading ? 0.6 : 1,
                },
              ]}
            >
              <Text style={[styles.btnText, { color: colors.primaryForeground }]}>
                Да, сохранить
              </Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.4)",
    justifyContent: "center",
    alignItems: "center",
    padding: 20,
  },
  card: {
    width: "100%",
    maxWidth: 480,
    padding: 20,
  },
  title: {
    fontSize: 18,
    fontFamily: "Inter_600SemiBold",
    marginBottom: 4,
  },
  subtitle: {
    fontSize: 13,
    fontFamily: "Inter_400Regular",
  },
  fieldLabel: {
    fontSize: 11,
    fontFamily: "Inter_600SemiBold",
    letterSpacing: 0.4,
    marginBottom: 4,
  },
  was: {
    fontSize: 14,
    fontFamily: "Inter_400Regular",
    fontStyle: "italic",
    marginBottom: 4,
  },
  now: {
    fontSize: 15,
    fontFamily: "Inter_500Medium",
  },
  actions: {
    flexDirection: "row",
    gap: 10,
    marginTop: 8,
  },
  btn: {
    flex: 1,
    paddingVertical: 14,
    alignItems: "center",
  },
  btnText: {
    fontSize: 15,
    fontFamily: "Inter_600SemiBold",
  },
});
