export interface Publication {
  title: string;
  body: string;
  date: string | null;
  category: string | null;
}
export interface Restaurant { name: string; address: string }
export interface Person { name: string; position: string; restaurant: string }
export interface Task { title: string; status: string; critical: boolean; due_at: string | null; restaurant: string }
export interface Notification { kind: string; created_at: string; read: boolean; restaurant: string }

export interface WorkspaceData {
  home: {
    news: Publication[];
    tasks?: Task[];
    notifications?: Notification[];
    metrics?: { restaurants: number; people: number };
  };
  people: { people: Person[] };
  restaurants: { restaurants: Restaurant[] };
  standards: { standards: Publication[] };
  control: { checks: { title: string; due_at: string; restaurant: string; complete: boolean }[] };
  sales: { revenue: number | null; from: string; to: string; restaurants: Restaurant[] };
  timesheet: { restaurants: Restaurant[] };
  personal_timesheet: { month: string; entries: { restaurant: string; hours: number }[] };
}

export type WorkspaceSection = keyof WorkspaceData;
