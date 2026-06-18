import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import React, { useState } from "react";
import {
  Alert,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Button, Card } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { useAcceptInvitation } from "@/lib/queries";

export default function AcceptInviteScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const accept = useAcceptInvitation();
  const [token, setToken] = useState("");

  const onPaste = async () => {
    try {
      const v = await Clipboard.getStringAsync();
      if (v) setToken(v.trim());
    } catch {}
  };

  const onAccept = async () => {
    const t = token.trim();
    if (!t) {
      Alert.alert("Введите токен приглашения");
      return;
    }
    try {
      const r = await accept.mutateAsync(t);
      Alert.alert(
        "Готово",
        `Вы добавлены в пространство #${r.workspace_id} как ${r.role}.`,
        [
          {
            text: "ОК",
            onPress: () => router.replace("/team"),
          },
        ],
      );
    } catch (e) {
      Alert.alert("Не удалось", (e as Error).message);
    }
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}>
        <Card>
          <Text style={[styles.h, { color: colors.foreground }]}>
            Принять приглашение
          </Text>
          <Text style={{ color: colors.mutedForeground, marginTop: 6, fontSize: 14, lineHeight: 20 }}>
            Владелец рабочего пространства должен передать вам токен
            (длинная случайная строка). Вставьте его ниже и нажмите «Принять».
          </Text>

          <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 16 }]}>
            ТОКЕН ПРИГЛАШЕНИЯ
          </Text>
          <TextInput
            value={token}
            onChangeText={setToken}
            placeholder="Например: 9f3c8a..."
            placeholderTextColor={colors.mutedForeground}
            autoCapitalize="none"
            autoCorrect={false}
            multiline
            style={[
              styles.input,
              {
                color: colors.foreground,
                backgroundColor: colors.background,
                borderColor: colors.border,
                borderRadius: colors.radius,
              },
            ]}
          />
          <View style={{ height: 12 }} />
          <Button
            title="Вставить из буфера"
            variant="secondary"
            icon="clipboard"
            onPress={onPaste}
          />
          <View style={{ height: 12 }} />
          <Button
            title="Принять приглашение"
            icon="check"
            onPress={onAccept}
            loading={accept.isPending}
          />
        </Card>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  h: {
    fontSize: 20,
    fontFamily: "Inter_700Bold",
  },
  label: {
    fontSize: 11,
    fontFamily: "Inter_600SemiBold",
    letterSpacing: 0.4,
    marginBottom: 6,
  },
  input: {
    fontSize: 14,
    fontFamily: "Inter_500Medium",
    padding: 12,
    borderWidth: 1,
    minHeight: 64,
    textAlignVertical: "top",
  },
});
