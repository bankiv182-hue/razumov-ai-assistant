import { useRouter } from "expo-router";
import React, { useState } from "react";
import {
  Alert,
  Platform,
  Pressable,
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
import { useCreateHabit } from "@/lib/queries";
import { proofreadFields, type ProofreadFieldResult } from "@/lib/proofread";

const FREQS: Array<{ key: string; label: string }> = [
  { key: "daily", label: "Ежедневно" },
  { key: "weekly", label: "Еженедельно" },
];

export default function NewHabitScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const create = useCreateHabit();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [frequency, setFrequency] = useState("daily");
  const [checking, setChecking] = useState(false);
  const [pfFields, setPfFields] = useState<Record<string, ProofreadFieldResult> | null>(null);

  const persist = async (t: string, d: string) => {
    try {
      await create.mutateAsync({
        name: t,
        description: d || undefined,
        frequency,
      } as any);
      router.back();
    } catch (e) {
      Alert.alert("Ошибка", (e as Error).message);
    }
  };

  const onSave = async () => {
    const t = title.trim();
    const d = description.trim();
    if (!t) {
      Alert.alert("Введите название");
      return;
    }
    setChecking(true);
    const res = await proofreadFields({ title: t, description: d });
    setChecking(false);
    if (!res.any_changed) {
      await persist(t, d);
      return;
    }
    setPfFields(res.fields);
  };

  const onUseCorrected = async () => {
    if (!pfFields) return;
    const t = pfFields.title?.corrected ?? title.trim();
    const d = pfFields.description?.corrected ?? description.trim();
    setPfFields(null);
    await persist(t, d);
  };

  const onUseOriginal = async () => {
    if (!pfFields) return;
    setPfFields(null);
    await persist(title.trim(), description.trim());
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <KeyboardAwareScrollView
        contentContainerStyle={{
          padding: 16,
          paddingTop: Platform.OS === "web" ? 16 : 8,
          paddingBottom: insets.bottom + 100,
        }}
        bottomOffset={20}
      >
        <Text style={[styles.label, { color: colors.mutedForeground }]}>НАЗВАНИЕ</Text>
        <TextInput
          value={title}
          onChangeText={setTitle}
          placeholder="Например: Чтение 30 минут"
          placeholderTextColor={colors.mutedForeground}
          style={[styles.input, { color: colors.foreground, backgroundColor: colors.card, borderRadius: colors.radius }]}
        />
        <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 16 }]}>ОПИСАНИЕ</Text>
        <TextInput
          value={description}
          onChangeText={setDescription}
          placeholder="Зачем эта привычка"
          placeholderTextColor={colors.mutedForeground}
          multiline
          textAlignVertical="top"
          style={[styles.input, { color: colors.foreground, backgroundColor: colors.card, borderRadius: colors.radius, minHeight: 80 }]}
        />
        <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 16 }]}>ЧАСТОТА</Text>
        <View style={{ flexDirection: "row", gap: 8 }}>
          {FREQS.map((f) => (
            <Pressable
              key={f.key}
              onPress={() => setFrequency(f.key)}
              style={[
                styles.freq,
                {
                  backgroundColor:
                    frequency === f.key ? colors.primary : colors.secondary,
                },
              ]}
            >
              <Text
                style={{
                  color:
                    frequency === f.key
                      ? colors.primaryForeground
                      : colors.foreground,
                  fontFamily: "Inter_600SemiBold",
                  fontSize: 14,
                }}
              >
                {f.label}
              </Text>
            </Pressable>
          ))}
        </View>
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
          title="Создать"
          icon="plus"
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
  input: {
    fontSize: 16,
    fontFamily: "Inter_500Medium",
    padding: 14,
  },
  freq: {
    flex: 1,
    paddingVertical: 14,
    alignItems: "center",
    borderRadius: 12,
  },
  footer: {
    padding: 16,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
});
