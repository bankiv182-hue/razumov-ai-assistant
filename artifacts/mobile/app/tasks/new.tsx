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
import { useCreateTask } from "@/lib/queries";
import { proofreadFields, type ProofreadFieldResult } from "@/lib/proofread";

const PRIORITIES: Array<"low" | "medium" | "high"> = ["low", "medium", "high"];

export default function NewTaskScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const create = useCreateTask();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<"low" | "medium" | "high">("medium");
  const [checking, setChecking] = useState(false);
  const [pfFields, setPfFields] = useState<Record<string, ProofreadFieldResult> | null>(null);

  const persist = async (t: string, d: string) => {
    try {
      await create.mutateAsync({
        title: t,
        description: d || undefined,
        priority,
        status: "open",
      });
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
        <Field label="НАЗВАНИЕ">
          <TextInput
            value={title}
            onChangeText={setTitle}
            placeholder="Что нужно сделать"
            placeholderTextColor={colors.mutedForeground}
            style={[styles.input, { color: colors.foreground, backgroundColor: colors.card, borderRadius: colors.radius }]}
          />
        </Field>
        <Field label="ОПИСАНИЕ">
          <TextInput
            value={description}
            onChangeText={setDescription}
            placeholder="Детали..."
            placeholderTextColor={colors.mutedForeground}
            multiline
            textAlignVertical="top"
            style={[
              styles.input,
              {
                color: colors.foreground,
                backgroundColor: colors.card,
                borderRadius: colors.radius,
                minHeight: 100,
              },
            ]}
          />
        </Field>
        <Field label="ПРИОРИТЕТ">
          <View style={{ flexDirection: "row", gap: 8 }}>
            {PRIORITIES.map((p) => (
              <Pressable
                key={p}
                onPress={() => setPriority(p)}
                style={[
                  styles.priority,
                  {
                    backgroundColor:
                      priority === p ? colors.primary : colors.secondary,
                  },
                ]}
              >
                <Text
                  style={{
                    color:
                      priority === p
                        ? colors.primaryForeground
                        : colors.foreground,
                    fontFamily: "Inter_600SemiBold",
                    fontSize: 13,
                  }}
                >
                  {p === "low" ? "Низкий" : p === "medium" ? "Средний" : "Высокий"}
                </Text>
              </Pressable>
            ))}
          </View>
        </Field>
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

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  const colors = useColors();
  return (
    <View style={{ marginBottom: 16 }}>
      <Text
        style={{
          color: colors.mutedForeground,
          fontSize: 12,
          fontFamily: "Inter_600SemiBold",
          letterSpacing: 0.4,
          marginBottom: 8,
          paddingHorizontal: 4,
        }}
      >
        {label}
      </Text>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  input: {
    fontSize: 16,
    fontFamily: "Inter_500Medium",
    padding: 14,
  },
  priority: {
    flex: 1,
    paddingVertical: 12,
    alignItems: "center",
    borderRadius: 12,
  },
  footer: {
    padding: 16,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
});
