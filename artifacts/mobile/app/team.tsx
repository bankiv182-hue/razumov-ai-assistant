import { Feather } from "@expo/vector-icons";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import React, { useState } from "react";
import {
  Alert,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import {
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Loading,
  Section,
} from "@/components/UI";
import { useColors } from "@/hooks/useColors";
import { ROLE_LABELS } from "@/lib/api";
import {
  useCreateInvitation,
  useInvitations,
  useMe,
  useMembers,
  useMyWorkspaces,
  useRemoveMember,
  useRevokeInvitation,
  useSwitchWorkspace,
  useUpdateMemberRole,
} from "@/lib/queries";

const INVITE_ROLES: Array<{ value: string; label: string; hint: string }> = [
  { value: "assistant", label: "Ассистент", hint: "Управление задачами и AI-предложениями" },
  { value: "member", label: "Участник", hint: "Создаёт задачи и заметки" },
  { value: "viewer", label: "Наблюдатель", hint: "Только просмотр" },
];

export default function TeamScreen() {
  const colors = useColors();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const me = useMe();
  const workspaces = useMyWorkspaces();
  const members = useMembers();
  const invitations = useInvitations();

  const switchWs = useSwitchWorkspace();
  const updateRole = useUpdateMemberRole();
  const removeMember = useRemoveMember();
  const createInv = useCreateInvitation();
  const revokeInv = useRevokeInvitation();

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteTg, setInviteTg] = useState("");
  const [inviteRole, setInviteRole] = useState<string>("assistant");

  const canInvite = (me.data?.permissions || []).includes("ws.invite");
  const canChangeRole = (me.data?.permissions || []).includes("ws.change_role");
  const canRemove = (me.data?.permissions || []).includes("ws.remove_member");

  const refreshing =
    me.isFetching || workspaces.isFetching || members.isFetching ||
    invitations.isFetching;
  const refetchAll = () => {
    me.refetch();
    workspaces.refetch();
    members.refetch();
    invitations.refetch();
  };

  const onInvite = async () => {
    const email = inviteEmail.trim() || null;
    const tg = inviteTg.trim() || null;
    if (!email && !tg) {
      Alert.alert("Укажите email или Telegram ID получателя");
      return;
    }
    try {
      const inv = await createInv.mutateAsync({
        role: inviteRole,
        email,
        telegram_id: tg,
      });
      setInviteEmail("");
      setInviteTg("");
      Alert.alert(
        "Приглашение создано",
        `Передайте получателю токен:\n\n${inv.token}`,
        [
          { text: "Закрыть", style: "cancel" },
          {
            text: "Скопировать",
            onPress: () => {
              Clipboard.setStringAsync(inv.token).catch(() => undefined);
            },
          },
        ],
      );
    } catch (e) {
      Alert.alert("Не удалось", (e as Error).message);
    }
  };

  const onChangeRole = (memberId: number, currentRole: string) => {
    const opts = (["assistant", "member", "viewer"] as const).filter(
      (r) => r !== currentRole,
    );
    Alert.alert("Сменить роль", undefined, [
      ...opts.map((r) => ({
        text: ROLE_LABELS[r],
        onPress: () => {
          updateRole.mutate({ id: memberId, role: r });
        },
      })),
      { text: "Отмена", style: "cancel" as const },
    ]);
  };

  const onRemove = (memberId: number, name: string) => {
    Alert.alert(`Удалить «${name}»?`, "Доступ будет отозван.", [
      { text: "Отмена", style: "cancel" },
      {
        text: "Удалить",
        style: "destructive",
        onPress: () => removeMember.mutate(memberId),
      },
    ]);
  };

  const onRevokeInvite = (id: number) => {
    Alert.alert("Отозвать приглашение?", undefined, [
      { text: "Отмена", style: "cancel" },
      {
        text: "Отозвать",
        style: "destructive",
        onPress: () => revokeInv.mutate(id),
      },
    ]);
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={{
          padding: 16,
          paddingBottom: insets.bottom + 24,
        }}
      >
        <View style={styles.header}>
          <View style={{ flex: 1 }}>
            <Text style={[styles.title, { color: colors.foreground }]}>
              Команда
            </Text>
            {me.data?.workspace?.name ? (
              <Text style={{ color: colors.mutedForeground, fontSize: 13, marginTop: 2 }}>
                {me.data.workspace.name} · {me.data.role_label || ROLE_LABELS[me.data.role] || me.data.role}
              </Text>
            ) : null}
          </View>
          <Pressable
            onPress={() => router.push("/accept-invite")}
            style={({ pressed }) => [
              styles.iconBtn,
              { backgroundColor: colors.secondary, opacity: pressed ? 0.7 : 1 },
            ]}
          >
            <Feather name="mail" size={18} color={colors.primary} />
          </Pressable>
          <View style={{ width: 8 }} />
          <Pressable
            onPress={refetchAll}
            style={({ pressed }) => [
              styles.iconBtn,
              { backgroundColor: colors.secondary, opacity: pressed ? 0.7 : 1 },
            ]}
          >
            <Feather name="refresh-cw" size={18} color={colors.primary} />
          </Pressable>
        </View>

        {(me.error || members.error || workspaces.error || invitations.error) ? (
          <ErrorBanner
            message={
              ((me.error || members.error || workspaces.error || invitations.error) as Error).message ||
              "Не удалось загрузить данные"
            }
            onRetry={refetchAll}
          />
        ) : null}

        {/* Workspace switcher */}
        {workspaces.data && workspaces.data.length > 1 ? (
          <Section title="Пространства">
            {workspaces.data.map((w) => {
              const isActive = me.data?.workspace?.id === w.id;
              return (
                <Card
                  key={w.id}
                  style={styles.wsRow}
                  onPress={
                    isActive
                      ? undefined
                      : () => switchWs.mutate(w.id)
                  }
                >
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }}>
                      {w.name}
                    </Text>
                    <Text style={{ color: colors.mutedForeground, fontSize: 12, marginTop: 2 }}>
                      {ROLE_LABELS[w.role || ""] || w.role || ""}
                      {w.is_personal ? " · личное" : ""}
                    </Text>
                  </View>
                  {isActive ? (
                    <Feather name="check" size={18} color={colors.primary} />
                  ) : (
                    <Feather name="chevron-right" size={18} color={colors.mutedForeground} />
                  )}
                </Card>
              );
            })}
          </Section>
        ) : null}

        {/* Invite */}
        {canInvite ? (
          <Section title="Пригласить">
            <Card>
              <Text style={[styles.label, { color: colors.mutedForeground }]}>
                EMAIL (необязательно)
              </Text>
              <TextInput
                value={inviteEmail}
                onChangeText={setInviteEmail}
                placeholder="user@example.com"
                placeholderTextColor={colors.mutedForeground}
                keyboardType="email-address"
                autoCapitalize="none"
                autoCorrect={false}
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
              <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 12 }]}>
                TELEGRAM ID (необязательно)
              </Text>
              <TextInput
                value={inviteTg}
                onChangeText={setInviteTg}
                placeholder="123456789"
                placeholderTextColor={colors.mutedForeground}
                keyboardType="number-pad"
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
              <Text style={[styles.label, { color: colors.mutedForeground, marginTop: 12 }]}>
                РОЛЬ
              </Text>
              <View style={styles.roleRow}>
                {INVITE_ROLES.map((r) => {
                  const active = inviteRole === r.value;
                  return (
                    <Pressable
                      key={r.value}
                      onPress={() => setInviteRole(r.value)}
                      style={({ pressed }) => [
                        styles.rolePill,
                        {
                          backgroundColor: active ? colors.primary : colors.secondary,
                          opacity: pressed ? 0.85 : 1,
                        },
                      ]}
                    >
                      <Text
                        style={{
                          color: active ? colors.primaryForeground : colors.foreground,
                          fontFamily: "Inter_600SemiBold",
                          fontSize: 13,
                        }}
                      >
                        {r.label}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
              <Text style={{ color: colors.mutedForeground, fontSize: 12, marginTop: 8 }}>
                {INVITE_ROLES.find((r) => r.value === inviteRole)?.hint}
              </Text>
              <View style={{ marginTop: 16 }}>
                <Button
                  title="Создать приглашение"
                  icon="user-plus"
                  onPress={onInvite}
                  loading={createInv.isPending}
                />
              </View>
            </Card>
          </Section>
        ) : null}

        {/* Pending invitations */}
        {invitations.data && invitations.data.length > 0 ? (
          <Section title="Ожидают подтверждения">
            {invitations.data.map((inv) => (
              <Card key={inv.id} style={styles.inviteRow}>
                <View style={{ flex: 1 }}>
                  <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 14 }}>
                    {inv.email || (inv.telegram_id ? `TG ${inv.telegram_id}` : "—")}
                  </Text>
                  <Text style={{ color: colors.mutedForeground, fontSize: 12, marginTop: 2 }}>
                    {inv.role_label || ROLE_LABELS[inv.role] || inv.role}
                  </Text>
                  <Pressable
                    onPress={() => {
                      Clipboard.setStringAsync(inv.token).catch(() => undefined);
                      if (Platform.OS === "android") {
                        Alert.alert("Скопировано");
                      }
                    }}
                    style={{ marginTop: 6 }}
                  >
                    <Text style={{ color: colors.primary, fontSize: 12, fontFamily: "Inter_500Medium" }}>
                      Скопировать токен
                    </Text>
                  </Pressable>
                </View>
                <Pressable
                  onPress={() => onRevokeInvite(inv.id)}
                  hitSlop={12}
                >
                  <Feather name="x-circle" size={20} color={colors.destructive} />
                </Pressable>
              </Card>
            ))}
          </Section>
        ) : null}

        {/* Members */}
        <Section title="Участники">
          {members.isLoading ? (
            <Loading />
          ) : !members.data || members.data.length === 0 ? (
            <EmptyState
              icon="users"
              title="Пока никого нет"
              subtitle="Пригласите ассистента, чтобы начать работать вместе"
            />
          ) : (
            members.data.map((m) => {
              const name =
                m.display_name ||
                m.first_name ||
                m.username ||
                m.email ||
                (m.telegram_id ? `TG ${m.telegram_id}` : `#${m.id}`);
              const isOwner = m.role === "owner";
              return (
                <Card key={m.id} style={styles.memberRow}>
                  <View
                    style={[
                      styles.avatar,
                      { backgroundColor: colors.primary + "20" },
                    ]}
                  >
                    <Text
                      style={{
                        color: colors.primary,
                        fontFamily: "Inter_700Bold",
                        fontSize: 14,
                      }}
                    >
                      {(name || "?").slice(0, 1).toUpperCase()}
                    </Text>
                  </View>
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }}>
                      {name}
                    </Text>
                    <Text style={{ color: colors.mutedForeground, fontSize: 12, marginTop: 2 }}>
                      {m.role_label || ROLE_LABELS[m.role] || m.role}
                      {m.email ? ` · ${m.email}` : ""}
                    </Text>
                  </View>
                  {!isOwner && canChangeRole ? (
                    <Pressable
                      onPress={() => onChangeRole(m.id, m.role)}
                      hitSlop={10}
                      style={{ marginRight: 12 }}
                    >
                      <Feather name="edit-2" size={16} color={colors.primary} />
                    </Pressable>
                  ) : null}
                  {!isOwner && canRemove ? (
                    <Pressable
                      onPress={() => onRemove(m.id, name)}
                      hitSlop={10}
                    >
                      <Feather name="trash-2" size={16} color={colors.destructive} />
                    </Pressable>
                  ) : null}
                </Card>
              );
            })
          )}
        </Section>

        <Section title="Получили приглашение?">
          <Card onPress={() => router.push("/accept-invite")}>
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <View
                style={[
                  styles.avatar,
                  { backgroundColor: colors.success + "20" },
                ]}
              >
                <Feather name="mail" size={16} color={colors.success} />
              </View>
              <View style={{ flex: 1 }}>
                <Text style={{ color: colors.foreground, fontFamily: "Inter_600SemiBold", fontSize: 15 }}>
                  Принять приглашение
                </Text>
                <Text style={{ color: colors.mutedForeground, fontSize: 12, marginTop: 2 }}>
                  Введите токен, чтобы присоединиться к чужому пространству
                </Text>
              </View>
              <Feather name="chevron-right" size={18} color={colors.mutedForeground} />
            </View>
          </Card>
        </Section>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  header: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 16,
  },
  title: {
    fontSize: 28,
    fontFamily: "Inter_700Bold",
  },
  iconBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  wsRow: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 8,
  },
  label: {
    fontSize: 11,
    fontFamily: "Inter_600SemiBold",
    letterSpacing: 0.4,
    marginBottom: 6,
  },
  input: {
    fontSize: 15,
    fontFamily: "Inter_500Medium",
    padding: 12,
    borderWidth: 1,
  },
  roleRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  rolePill: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 999,
  },
  inviteRow: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 8,
  },
  memberRow: {
    flexDirection: "row",
    alignItems: "center",
    marginBottom: 8,
  },
  avatar: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
    marginRight: 12,
  },
});
