import { RepoWorkspacePage, type RepoRouteProps } from "../repo-workspace-page";

export const dynamic = "force-dynamic";

export default async function LabsWorkspace(props: RepoRouteProps) {
  return <RepoWorkspacePage {...props} />;
}
