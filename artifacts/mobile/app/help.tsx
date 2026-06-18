import { Feather } from "@expo/vector-icons";
import React from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Card, Section } from "@/components/UI";
import { useColors } from "@/hooks/useColors";

type HelpItem = { title: string; body: string };

const SECTIONS: Array<{ icon: React.ComponentProps<typeof Feather>["name"]; title: string; items: HelpItem[] }> = [
  {
    icon: "navigation",
    title: "С чего начать",
    items: [
      { title: "Войдите по коду", body: "В Telegram-боте отправьте /web — придёт одноразовый код для входа в приложение и веб-дашборд." },
      { title: "Сменить сервер", body: "В разделе «Настройки» можно поменять адрес backend, если вы используете свою копию." },
      { title: "Подключите интеграции", body: "Gmail, Yandex и Google Calendar подключаются через веб-дашборд (раздел «Интеграции»)." },
    ],
  },
  {
    icon: "home",
    title: "Сегодня",
    items: [
      { title: "Стат-блоки", body: "Сделано — задачи, выполненные сегодня. Просрочено — задачи с прошедшим дедлайном. AI — количество предложений на подтверждение." },
      { title: "План на сегодня", body: "Сгенерирован AI на основе ваших задач. Иконка «обновить» рядом с заголовком запускает новый запрос." },
      { title: "Стратегия", body: "AI-обзор приоритетов на неделю. Обновляется при свайпе вниз." },
      { title: "Быстрые действия", body: "Создать задачу, заметку, открыть поиск или аналитику." },
    ],
  },
  {
    icon: "check-square",
    title: "Задачи",
    items: [
      { title: "Добавить", body: "Кнопка «+» вверху экрана. Включите «AI-разбор», чтобы бот сам определил приоритет, категорию и срок." },
      { title: "Чек-бокс", body: "Отметить задачу выполненной. Сразу обновляется аналитика и серии." },
      { title: "Свайп влево", body: "Удалить задачу или изменить дедлайн (если поддерживается на платформе)." },
      { title: "Цвет", body: "🟥 urgent · 🟧 high · 🟨 medium · 🟩 low." },
    ],
  },
  {
    icon: "file-text",
    title: "Заметки",
    items: [
      { title: "Создать", body: "AI выделит summary, теги и список действий из текста." },
      { title: "Поиск", body: "Семантический — по смыслу, а не только по словам." },
      { title: "Приватность", body: "По умолчанию заметки приватные: ассистенты их не видят, пока вы не измените видимость." },
    ],
  },
  {
    icon: "zap",
    title: "AI-предложения",
    items: [
      { title: "Откуда", body: "Из писем (Gmail/Yandex) и встреч (Google Calendar) — если эти источники подключены." },
      { title: "Подтвердить", body: "Создаст задачу с предложенными параметрами." },
      { title: "Отклонить", body: "Скроет предложение и запомнит, что от этого источника такие задачи не нужны." },
    ],
  },
  {
    icon: "message-square",
    title: "WhatsApp Business — подключение",
    items: [
      {
        title: "Что нужно",
        body:
          "Аккаунт Meta Business + Meta for Developers, бизнес-номер телефона (не используется в обычном WhatsApp) и публичный HTTPS-адрес дашборда.",
      },
      {
        title: "Шаг 1. Приложение в Meta",
        body:
          "На developers.facebook.com создайте приложение типа Business, добавьте продукт «WhatsApp» и привяжите к Meta Business Account. Meta выдаст тестовый номер и временный access token.",
      },
      {
        title: "Шаг 2. Verify token",
        body:
          "Придумайте длинную случайную строку. Задайте её в переменной окружения WHATSAPP_VERIFY_TOKEN на сервере и перезапустите его.",
      },
      {
        title: "Шаг 3. Настройка webhook",
        body:
          "В приложении Meta: WhatsApp → Configuration → Webhook. Callback URL: https://<ваш-домен>/api/whatsapp/webhook, Verify Token — та же строка. Нажмите «Verify and Save», затем подпишитесь на поле messages.",
      },
      {
        title: "Шаг 4. Проверка",
        body:
          "Отправьте сообщение на ваш бизнес-номер. В дашборде раздел «Входящие» с фильтром WhatsApp должен показать его за несколько секунд. Если бот сочтёт это задачей — она появится в «На подтверждение».",
      },
      {
        title: "Шаг 5. Продакшн",
        body:
          "Запросите права whatsapp_business_messaging и whatsapp_business_management в App Review, переключите приложение в Live и сгенерируйте долгоживущий System User Token.",
      },
      {
        title: "Если не работает",
        body:
          "Verify failed — токены не совпадают или сервер не перезапущен. Сообщения не приходят — не подписаны на поле messages или приложение в Development без добавленных тестовых номеров. 403 — истёк access token, сгенерируйте новый.",
      },
    ],
  },
  {
    icon: "users",
    title: "Команда и роли",
    items: [
      { title: "Пространства", body: "Каждый пользователь имеет личное пространство. Можно состоять в нескольких — переключайтесь сверху раздела «Команда»." },
      { title: "Владелец", body: "Полный доступ ко всему, включая приватные данные." },
      { title: "Ассистент", body: "Управляет задачами, заметками и AI-предложениями. Не видит приватных заметок владельца." },
      { title: "Участник", body: "Создаёт и редактирует задачи и заметки." },
      { title: "Наблюдатель", body: "Только просмотр." },
      { title: "Пригласить", body: "На странице «Команда» введите email или Telegram ID, выберите роль и нажмите «Создать». Скопируйте токен и передайте получателю." },
      { title: "Принять", body: "Кнопка-конверт в шапке «Команды» открывает экран ввода токена." },
    ],
  },
  {
    icon: "calendar",
    title: "Календарь · Привычки · Аналитика",
    items: [
      { title: "Календарь", body: "Сводка ближайших встреч из подключённых аккаунтов." },
      { title: "Привычки", body: "Ежедневные действия со счётчиком серий (streak)." },
      { title: "Аналитика", body: "Тренд выполнения за 14 дней, распределение по приоритетам." },
      { title: "Брифинг", body: "Утренний и вечерний обзор от AI с фокусом на день/неделю." },
    ],
  },
  {
    icon: "message-circle",
    title: "Команды бота",
    items: [
      { title: "/start", body: "Регистрация и приветствие." },
      { title: "/web", body: "Одноразовый код для входа в приложение и дашборд." },
      { title: "/today", body: "Краткий план на сегодня." },
      { title: "/strategy", body: "Стратегия на неделю." },
      { title: "/notes", body: "Последние заметки." },
      { title: "/workspace", body: "Список ваших рабочих пространств и текущая роль." },
      { title: "/accept_invite ТОКЕН", body: "Принять приглашение, отправленное вам владельцем пространства." },
    ],
  },
  {
    icon: "lock",
    title: "Приватность",
    items: [
      { title: "Видимость", body: "Приватная — только автор. Видна пространству — все активные участники с подходящей ролью." },
      { title: "Шифрование", body: "Учётные данные интеграций хранятся в зашифрованном виде." },
    ],
  },
];

export default function HelpScreen() {
  const colors = useColors();
  const insets = useSafeAreaInsets();

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{ padding: 16, paddingBottom: insets.bottom + 24 }}
      >
        <Text style={[styles.intro, { color: colors.mutedForeground }]}>
          Краткое руководство по разделам и функциям мобильного приложения.
          Полная версия с поиском доступна в веб-дашборде в разделе «Инструкция».
        </Text>

        {SECTIONS.map((s) => (
          <Section key={s.title} title={s.title}>
            <Card>
              <View style={styles.sectionHead}>
                <View
                  style={[
                    styles.iconBox,
                    { backgroundColor: colors.primary + "18" },
                  ]}
                >
                  <Feather name={s.icon} size={18} color={colors.primary} />
                </View>
                <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }}>
                  {s.title}
                </Text>
              </View>
              {s.items.map((it, idx) => (
                <View
                  key={idx}
                  style={[
                    styles.item,
                    idx === s.items.length - 1 ? null : { borderBottomWidth: StyleSheet.hairlineWidth, borderColor: colors.border },
                  ]}
                >
                  <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 14 }}>
                    {it.title}
                  </Text>
                  <Text style={{ color: colors.mutedForeground, fontSize: 13, lineHeight: 19, marginTop: 4 }}>
                    {it.body}
                  </Text>
                </View>
              ))}
            </Card>
          </Section>
        ))}

        <Text style={{ color: colors.mutedForeground, fontSize: 12, textAlign: "center", marginTop: 8 }}>
          Если что-то непонятно — напишите боту в Telegram, он поможет.
        </Text>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  intro: {
    fontSize: 14,
    fontFamily: "Inter_400Regular",
    lineHeight: 20,
    marginBottom: 16,
    paddingHorizontal: 4,
  },
  sectionHead: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 8,
  },
  iconBox: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
    marginRight: 10,
  },
  item: {
    paddingVertical: 10,
  },
});
