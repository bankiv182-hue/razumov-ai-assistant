import { useRouter } from "expo-router";
import React from "react";

import { Row, Section } from "@/components/UI";
import { Screen } from "@/components/Screen";
import { useAuth } from "@/lib/auth";

export default function MoreScreen() {
  const router = useRouter();
  const { telegramId } = useAuth();

  return (
    <Screen title="Ещё" subtitle={telegramId ? `ID: ${telegramId}` : undefined}>
      <Section title="Инструменты">
        <Row
          icon="calendar"
          title="Календарь"
          subtitle="События и инсайты"
          onPress={() => router.push("/calendar")}
        />
        <Row
          icon="repeat"
          title="Привычки"
          subtitle="Серии и ежедневные практики"
          onPress={() => router.push("/habits")}
        />
        <Row
          icon="bar-chart-2"
          title="Аналитика"
          subtitle="Продуктивность за неделю"
          onPress={() => router.push("/analytics")}
        />
        <Row
          icon="book-open"
          title="Брифинг"
          subtitle="Утренний и вечерний обзор"
          onPress={() => router.push("/briefs")}
        />
        <Row
          icon="search"
          title="Семантический поиск"
          subtitle="Поиск по заметкам через AI"
          onPress={() => router.push("/search")}
        />
      </Section>

      <Section title="Команда">
        <Row
          icon="users"
          title="Команда и роли"
          subtitle="Участники пространства, приглашения, переключение"
          onPress={() => router.push("/team")}
        />
        <Row
          icon="mail"
          title="Принять приглашение"
          subtitle="По токену от владельца"
          onPress={() => router.push("/accept-invite")}
        />
      </Section>

      <Section title="Аккаунт">
        <Row
          icon="settings"
          title="Настройки"
          onPress={() => router.push("/settings")}
        />
        <Row
          icon="help-circle"
          title="Инструкция"
          subtitle="Как пользоваться разделами и кнопками"
          onPress={() => router.push("/help")}
        />
      </Section>
    </Screen>
  );
}
