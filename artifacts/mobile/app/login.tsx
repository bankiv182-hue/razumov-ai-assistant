import { Feather } from "@expo/vector-icons";
import { LinearGradient } from "expo-linear-gradient";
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
import { useColors } from "@/hooks/useColors";
import { useAuth } from "@/lib/auth";
import { ApiError } from "@/lib/api";

export default function LoginScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();
  const { signIn } = useAuth();
  const [telegramId, setTelegramId] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async () => {
    if (!telegramId.trim() || !code.trim()) {
      Alert.alert("Введите Telegram ID и код");
      return;
    }
    setLoading(true);
    try {
      await signIn(telegramId.trim(), code.trim());
    } catch (e) {
      const msg =
        e instanceof ApiError
          ? e.message
          : "Не удалось войти. Проверьте код и подключение.";
      Alert.alert("Ошибка входа", msg);
    } finally {
      setLoading(false);
    }
  };

  const topPad = Platform.OS === "web" ? 67 : insets.top;

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <LinearGradient
        colors={[colors.primary + "30", colors.background]}
        style={StyleSheet.absoluteFill}
      />
      <KeyboardAwareScrollView
        contentContainerStyle={[
          styles.scroll,
          { paddingTop: topPad + 60, paddingBottom: insets.bottom + 24 },
        ]}
        bottomOffset={20}
        keyboardShouldPersistTaps="handled"
      >
        <View
          style={[
            styles.logo,
            { backgroundColor: colors.primary },
          ]}
        >
          <Feather name="zap" size={36} color={colors.primaryForeground} />
        </View>
        <Text style={[styles.title, { color: colors.foreground }]}>
          AI Assistant
        </Text>
        <Text style={[styles.subtitle, { color: colors.mutedForeground }]}>
          Войдите с помощью одноразового кода из Telegram-бота
        </Text>

        <View style={styles.steps}>
          <Step number={1} text="Откройте бота в Telegram" />
          <Step number={2} text="Отправьте команду /web" />
          <Step number={3} text="Введите ID и код ниже" />
        </View>

        <View style={styles.form}>
          <Field
            label="Telegram ID"
            value={telegramId}
            onChangeText={setTelegramId}
            placeholder="123456789"
            keyboardType="number-pad"
            icon="user"
          />
          <Field
            label="Код"
            value={code}
            onChangeText={setCode}
            placeholder="6 цифр"
            keyboardType="number-pad"
            icon="lock"
          />
          <Button title="Войти" onPress={onSubmit} loading={loading} />
        </View>

        <Pressable
          style={{ marginTop: 24, alignItems: "center" }}
          onPress={() => {
            Alert.prompt?.(
              "URL сервера",
              "Адрес backend",
              undefined,
              "plain-text",
            );
          }}
        >
          <Text
            style={{
              color: colors.mutedForeground,
              fontFamily: "Inter_500Medium",
              fontSize: 13,
            }}
          >
            a-razumov-assist.replit.app
          </Text>
        </Pressable>
      </KeyboardAwareScrollView>
    </View>
  );
}

function Step({ number, text }: { number: number; text: string }) {
  const colors = useColors();
  return (
    <View style={styles.step}>
      <View
        style={[
          styles.stepNum,
          { backgroundColor: colors.primary + "15" },
        ]}
      >
        <Text
          style={{
            color: colors.primary,
            fontFamily: "Inter_700Bold",
            fontSize: 13,
          }}
        >
          {number}
        </Text>
      </View>
      <Text
        style={{
          color: colors.foreground,
          fontFamily: "Inter_500Medium",
          fontSize: 14,
          flex: 1,
        }}
      >
        {text}
      </Text>
    </View>
  );
}

function Field({
  label,
  icon,
  ...props
}: {
  label: string;
  icon: React.ComponentProps<typeof Feather>["name"];
} & React.ComponentProps<typeof TextInput>) {
  const colors = useColors();
  return (
    <View style={{ marginBottom: 12 }}>
      <Text
        style={{
          color: colors.mutedForeground,
          fontFamily: "Inter_600SemiBold",
          fontSize: 12,
          marginBottom: 6,
          letterSpacing: 0.3,
        }}
      >
        {label.toUpperCase()}
      </Text>
      <View
        style={[
          styles.input,
          { backgroundColor: colors.card, borderColor: colors.border },
        ]}
      >
        <Feather
          name={icon}
          size={18}
          color={colors.mutedForeground}
          style={{ marginRight: 10 }}
        />
        <TextInput
          {...props}
          style={[styles.inputField, { color: colors.foreground }]}
          placeholderTextColor={colors.mutedForeground}
          autoCapitalize="none"
          autoCorrect={false}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  scroll: {
    paddingHorizontal: 24,
    flexGrow: 1,
  },
  logo: {
    width: 72,
    height: 72,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
    alignSelf: "center",
    marginBottom: 20,
  },
  title: {
    fontSize: 32,
    fontFamily: "Inter_700Bold",
    textAlign: "center",
    letterSpacing: -0.5,
  },
  subtitle: {
    fontSize: 15,
    fontFamily: "Inter_400Regular",
    textAlign: "center",
    marginTop: 6,
    marginBottom: 32,
    lineHeight: 21,
    paddingHorizontal: 12,
  },
  steps: {
    marginBottom: 32,
    gap: 12,
  },
  step: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
  },
  stepNum: {
    width: 28,
    height: 28,
    borderRadius: 14,
    alignItems: "center",
    justifyContent: "center",
  },
  form: { width: "100%" },
  input: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: 14,
    paddingVertical: 14,
    borderRadius: 12,
    borderWidth: 1,
  },
  inputField: {
    flex: 1,
    fontSize: 16,
    fontFamily: "Inter_500Medium",
    padding: 0,
  },
});
