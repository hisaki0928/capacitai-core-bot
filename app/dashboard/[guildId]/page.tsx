import { prisma } from "@/lib/prisma";
import { notFound } from "next/navigation";
import DashboardClient from "./DashboardClient";

export const dynamic = "force-dynamic";

interface Props {
  params: Promise<{ guildId: string }>;
}

export default async function DashboardPage({ params }: Props) {
  const { guildId } = await params;

  const guild = await prisma.guild.findUnique({ where: { guildId } });
  if (!guild) notFound();

  const tasks = await prisma.task.findMany({
    where: { guildId },
    orderBy: [{ deadline: "asc" }, { createdAt: "desc" }],
  });

  const serialized = tasks.map(t => ({
    ...t,
    deadline: t.deadline?.toISOString() ?? null,
    createdAt: t.createdAt.toISOString(),
    updatedAt: t.updatedAt.toISOString(),
  }));

  return <DashboardClient guild={{ ...guild, createdAt: guild.createdAt.toISOString(), updatedAt: guild.updatedAt.toISOString() }} tasks={serialized} />;
}
