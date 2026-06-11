import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { LandingPage } from "../src/components/LandingPage";
import { RepoGrid } from "../src/components/RepoGrid";
import { RepoWorkspace } from "../src/components/RepoWorkspace";
import { getRepoOverview, getRepoOverviewById, getRepoOverviewFromGitHub } from "../src/lib/api";
import type { CurrentUser } from "../src/lib/contracts";
import { API_BASE_URL } from "../src/lib/server-config";

export type RepoRouteProps = {
  searchParams?: Promise<{
    path?: string;
    github_url?: string;
  }>;
};

async function getServerCurrentUser(): Promise<{ user: CurrentUser | null; authEnabled: boolean }> {
  const cookieStore = await cookies();
  const cookieHeader = cookieStore.getAll().map((c) => `${c.name}=${c.value}`).join("; ");
  try {
    const resp = await fetch(new URL("/auth/me", API_BASE_URL).toString(), {
      headers: cookieHeader ? { cookie: cookieHeader } : {},
      cache: "no-store",
    });
    if (resp.ok) {
      const user = (await resp.json()) as CurrentUser;
      return { user, authEnabled: user.authEnabled };
    }
    if (resp.status === 401) return { user: null, authEnabled: true };
    return { user: null, authEnabled: false };
  } catch {
    return { user: null, authEnabled: false };
  }
}

export async function RepoWorkspacePage({ searchParams }: RepoRouteProps) {
  const [params, { user, authEnabled }] = await Promise.all([
    searchParams,
    getServerCurrentUser(),
  ]);

  if (authEnabled && !user) {
    redirect("/login");
  }

  const isExploring = !!(params?.path ?? params?.github_url);

  if (!isExploring) {
    return (
      <LandingPage currentUser={user}>
        <RepoGrid />
      </LandingPage>
    );
  }

  if (params?.github_url) {
    const result = await getRepoOverviewFromGitHub({ githubUrl: params.github_url });
    return (
      <RepoWorkspace
        overview={result.overview}
        repoPath={params.github_url}
        source={result.source}
        error={result.error}
        currentUser={user}
      />
    );
  }

  const repoPath = params!.path!;

  if (/^(github|gitlab)-/.test(repoPath)) {
    try {
      const overview = await getRepoOverviewById(repoPath);
      return <RepoWorkspace overview={overview} repoPath={repoPath} source="api" currentUser={user} />;
    } catch {
      return <RepoWorkspace overview={null} repoPath={repoPath} source="error" error="Failed to load repo overview" currentUser={user} />;
    }
  }

  const result = await getRepoOverview({ repoPath });
  return (
    <RepoWorkspace
      overview={result.overview}
      repoPath={repoPath}
      source={result.source}
      error={result.error}
      currentUser={user}
    />
  );
}
