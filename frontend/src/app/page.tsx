import { Workspace } from "@/components/workspace";

export default async function Home({ searchParams }: {
  searchParams: Promise<{ incident?: string | string[] }>;
}) {
  const { incident } = await searchParams;
  const id = typeof incident === "string" && /^[1-9]\d*$/.test(incident) ? Number(incident) : 0;
  const initialIncidentId = id > 0 && Number.isSafeInteger(id) ? id : null;
  return <Workspace key={initialIncidentId ?? "queue"} initialIncidentId={initialIncidentId} />;
}
