import React, { useEffect, useState } from "react";
import {
  Alert,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Button, Row, Section } from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { getBaseUrl, setBaseUrlValue } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function SettingsScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const { signOut, telegramId } = useAuth();
  const [url, setUrl] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    getBaseUrl().then(setUrl);
  }, []);

  const onSaveUrl = async () => {
    if (!url.trim().startsWith("http")) {
      Alert.alert("Введите корректный URL");
      return;
    }
    setSaving(true);
    try {
      await setBaseUrlValue(url.trim().replace(/\/$/, ""));
      Alert.alert("Сохранено", "Перезайдите для применения настроек");
    } finally {
      setSaving(false);
    }
  };

  const onLogout = () => {
    Alert.alert("Выйти?", undefined, [
      { text: "Отмена", style: "cancel" },
      { text: "Выйти", style: "destructive", onPress: () => signOut() },
    ]);
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
      >
        <Section title="Аккаунт">
          <Row icon="user" title="Telegram ID" rightText={telegramId || "—"} />
          <Row
            icon="log-out"
            title="Выйти"
            destructive
            onPress={onLogout}
          />
        </Section>

        <Section title="Сервер">
          <Text style={[styles.label, { color: colors.mutedForeground }]}>
            URL BACKEND
          </Text>
          <TextInput
            value={url}
            onChangeText={setUrl}
            placeholder="https://..."
            placeholderTextColor={colors.mutedForeground}
            autoCapitalize="none"
            autoCorrect={false}
            style={[
              styles.input,
              {
                color: colors.foreground,
                backgroundColor: colors.card,
                borderRadius: colors.radius,
                borderColor: colors.border,
              },
            ]}
          />
          <View style={{ marginTop: 12 }}>
            <Button
              title="Сохранить URL"
              icon="save"
              onPress={onSaveUrl}
              loading={saving}
            />
          </View>
        </Section>

        <Section title="О приложении">
          <Row icon="info" title="Версия" rightText="1.0.0" />
          <Row
            icon="message-circle"
            title="Бот Telegram"
            subtitle="Получайте обновления через бота"
          />
        </Section>
      </ScrollView>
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
    fontSize: 14,
    fontFamily: "Inter_500Medium",
    padding: 14,
    borderWidth: 1,
  },
});
