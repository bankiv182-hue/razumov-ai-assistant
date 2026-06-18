import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  AnalyticsData,
  CalendarInsights,
  DashboardSummary,
  Habit,
  Invitation,
  Me,
  Member,
  Note,
  PlanToday,
  StrategyResponse,
  Suggestion,
  Task,
  Workspace,
  api,
} from "./api";

// ---- Tasks ----
export function useTasks(includeDone: boolean = false) {
  return useQuery({
    queryKey: ["tasks", includeDone],
    queryFn: () => api.get<Task[]>(`/api/tasks?include_done=${includeDone}`),
  });
}

export function useCreateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Partial<Task>) => api.post<Task>("/api/tasks", data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
}

export function useUpdateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<Task> }) =>
      api.patch<Task>(`/api/tasks/${id}`, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
}

export function useDeleteTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/api/tasks/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
}

// ---- Notes ----
export function useNotes() {
  return useQuery({
    queryKey: ["notes"],
    queryFn: () => api.get<Note[]>("/api/notes"),
  });
}

export function useNote(id: number | null) {
  return useQuery({
    queryKey: ["note", id],
    queryFn: () => api.get<Note>(`/api/notes/${id}`),
    enabled: id !== null,
  });
}

export function useSearchNotes(query: string) {
  return useQuery({
    queryKey: ["notes-search", query],
    queryFn: () =>
      api.get<Note[]>(`/api/notes/search?q=${encodeURIComponent(query)}`),
    enabled: query.trim().length > 0,
  });
}

export function useCreateNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { title?: string; content: string }) => {
      // Backend expects { text } and runs its own AI extraction. Combine
      // the optional title with the body so titles aren't silently lost.
      const title = (data.title || "").trim();
      const content = data.content.trim();
      const text = title && title !== "Без названия"
        ? `${title}\n\n${content}`
        : content;
      return api.post<Note>("/api/notes", { text });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
}

export function useDeleteNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/api/notes/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
}

// ---- Habits ----
export function useHabits() {
  return useQuery({
    queryKey: ["habits"],
    queryFn: () => api.get<Habit[]>("/api/habits"),
  });
}

export function useCreateHabit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Partial<Habit>) => api.post<Habit>("/api/habits", data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["habits"] }),
  });
}

export function useUpdateHabit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<Habit> }) =>
      api.patch<Habit>(`/api/habits/${id}`, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["habits"] }),
  });
}

export function useDeleteHabit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/api/habits/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["habits"] }),
  });
}

// ---- Suggestions ----
export function useSuggestions() {
  return useQuery({
    queryKey: ["suggestions"],
    // Only show pending suggestions: already-confirmed/rejected ones must
    // not appear in the list, otherwise tapping their Accept/Reject button
    // returns 404 ("suggestion not found or already finalized").
    queryFn: () =>
      api.get<Suggestion[]>("/api/suggestions?status=needs_confirmation"),
  });
}

export function useConfirmSuggestion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.post<void>(`/api/suggestions/${id}/confirm`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["suggestions"] });
      qc.invalidateQueries({ queryKey: ["tasks"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useRejectSuggestion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.post<void>(`/api/suggestions/${id}/reject`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["suggestions"] }),
  });
}

// ---- Dashboard / Plan / Strategy ----
export function useDashboard() {
  return useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<DashboardSummary>("/api/dashboard/summary"),
  });
}

export function usePlanToday() {
  return useQuery({
    queryKey: ["plan-today"],
    queryFn: () => api.get<PlanToday>("/api/plan/today"),
  });
}

export function useStrategy() {
  return useQuery({
    queryKey: ["strategy"],
    queryFn: () => api.get<StrategyResponse>("/api/strategy/current"),
  });
}

// ---- Calendar / Analytics ----
export function useCalendarInsights() {
  return useQuery({
    queryKey: ["calendar"],
    queryFn: () => api.get<CalendarInsights>("/api/calendar/insights"),
  });
}

export function useAnalytics() {
  return useQuery({
    queryKey: ["analytics"],
    queryFn: () => api.get<AnalyticsData>("/api/analytics"),
  });
}

// ---- Workspaces / Team ----
export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => api.get<Me>("/api/me"),
    staleTime: 60_000,
  });
}

export function useMyWorkspaces() {
  return useQuery({
    queryKey: ["my-workspaces"],
    queryFn: () => api.get<Workspace[]>("/api/me/workspaces"),
    staleTime: 60_000,
  });
}

export function useSwitchWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (workspace_id: number) =>
      api.post<{ ok: boolean }>("/api/me/active_workspace", { workspace_id }),
    onSuccess: () => {
      qc.invalidateQueries();
    },
  });
}

export function useMembers() {
  return useQuery({
    queryKey: ["ws-members"],
    queryFn: () => api.get<Member[]>("/api/workspaces/current/members"),
  });
}

export function useUpdateMemberRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, role }: { id: number; role: string }) =>
      api.patch<Member>(`/api/workspaces/current/members/${id}`, { role }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws-members"] }),
  });
}

export function useRemoveMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.delete<void>(`/api/workspaces/current/members/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws-members"] }),
  });
}

export function useInvitations() {
  return useQuery({
    queryKey: ["ws-invitations"],
    queryFn: () =>
      api.get<Invitation[]>("/api/workspaces/current/invitations?only_pending=true"),
  });
}

export function useCreateInvitation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: {
      role: string;
      email?: string | null;
      telegram_id?: string | number | null;
    }) => api.post<Invitation>("/api/workspaces/current/invitations", data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws-invitations"] }),
  });
}

export function useRevokeInvitation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.delete<void>(`/api/workspaces/current/invitations/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws-invitations"] }),
  });
}

export function useAcceptInvitation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token: string) =>
      api.post<{ ok: boolean; workspace_id: number; role: string }>(
        "/api/invitations/accept",
        { token },
      ),
    onSuccess: () => qc.invalidateQueries(),
  });
}
