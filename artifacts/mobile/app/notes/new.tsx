import { useRouter } from "expo-router";
import React, { useState } from "react";
import {
  Alert,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Button } from "@/components/UI";
import { ProofreadModal } from "@/components/ProofreadModal";
import { useColors } from "@/hooks/useColors";
import { useCreateNote } from "@/lib/queries";
import { proofreadFields, type ProofreadFieldResult } from "@/lib/proofread";

export default function NewNoteScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const create = useCreateNote();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [checking, setChecking] = useState(false);
  const [pfFields, setPfFields] = useState<Record<string, ProofreadFieldResult> | null>(null);

  const persist = async (t: string, c: string) => {
    try {
      await create.mutateAsync({
        title: t || "Без названия",
        content: c,
      });
      router.back();
    } catch (e) {
      Alert.alert("Ошибка", (e as Error).message);
    }
  };

  const onSave = async () => {
    const t = title.trim();
    const c = content.trim();
    if (!t && !c) {
      Alert.alert("Заполните заметку");
      return;
    }
    setChecking(true);
    const res = await proofreadFields({ title: t, content: c });
    setChecking(false);
    if (!res.any_changed) {
      await persist(t, c);
      return;
    }
    setPfFields(res.fields);
  };

  const onUseCorrected = async () => {
    if (!pfFields) return;
    const t = pfFields.title?.corrected ?? title.trim();
    const c = pfFields.content?.corrected ?? content.trim();
    setPfFields(null);
    await persist(t, c);
  };

  const onUseOriginal = async () => {
    if (!pfFields) return;
    setPfFields(null);
    await persist(title.trim(), content.trim());
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <KeyboardAwareScrollView
        contentContainerStyle={{
          padding: 16,
          paddingBottom: insets.bottom + 100,
          paddingTop: Platform.OS === "web" ? 16 : 8,
        }}
        bottomOffset={20}
        keyboardShouldPersistTaps="handled"
      >
        <Text style={[styles.label, { color: colors.mutedForeground }]}>
          ЗАГОЛОВОК
        </Text>
        <TextInput
          value={title}
          onChangeText={setTitle}
          placeholder="Название"
          placeholderTextColor={colors.mutedForeground}
          style={[
            styles.title,
            { color: colors.foreground, backgroundColor: colors.card, borderRadius: colors.radius },
          ]}
        />
        <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 16 }]}>
          СОДЕРЖАНИЕ
        </Text>
        <TextInput
          value={content}
          onChangeText={setContent}
          placeholder="Заметка..."
          placeholderTextColor={colors.mutedForeground}
          multiline
          textAlignVertical="top"
          style={[
            styles.content,
            {
              color: colors.foreground,
              backgroundColor: colors.card,
              borderRadius: colors.radius,
            },
          ]}
        />
      </KeyboardAwareScrollView>
      <View
        style={[
          styles.footer,
          {
            backgroundColor: colors.background,
            borderTopColor: colors.border,
            paddingBottom: insets.bottom + 12,
          },
        ]}
      >
        <Button
          title="Сохранить"
          icon="save"
          onPress={onSave}
          loading={create.isPending || checking}
        />
      </View>
      <ProofreadModal
        visible={!!pfFields}
        fields={pfFields || {}}
        loading={create.isPending}
        onUseCorrected={onUseCorrected}
        onUseOriginal={onUseOriginal}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  label: {
    fontSize: 12,
    fontFamily: "Inter_600SemiBold",
    letterSpacing: 0.4,
    marginBottom: 8,
    paddingHorizontal: 4,
  },
  title: {
    fontSize: 18,
    fontFamily: "Inter_600SemiBold",
    padding: 14,
  },
  content: {
    fontSize: 16,
    fontFamily: "Inter_400Regular",
    padding: 14,
    minHeight: 280,
    lineHeight: 24,
  },
  footer: {
    padding: 16,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
});
