from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from src.collectors import (
    ArtifactCollector,
    BranchCollector,
    GitLabCollector,
    PipelineCollector,
    normalize_artifacts,
    normalize_branch,
    normalize_commit,
    normalize_job,
    normalize_pipeline,
    normalize_project,
)


class FakeGitLabClient:
    def __init__(self):
        self.projects = []
        self.project = {}
        self.pipelines = {}
        self.jobs = {}
        self.pipeline_jobs = {}
        self.branches = {}
        self.commits = {}
        self.calls = []

    @staticmethod
    def encode_path_segment(value):
        return quote(str(value), safe="")

    def get_all(self, endpoint, params=None):
        self.calls.append(("get_all", endpoint, dict(params or {})))
        return self.projects

    def get_project(self, project_id):
        self.calls.append(("get_project", project_id))
        return self.project

    def get_project_pipelines(self, project_id, params=None):
        self.calls.append(("pipelines", project_id, dict(params or {})))
        return self.pipelines.get(project_id, [])

    def get_project_jobs(self, project_id, params=None):
        self.calls.append(("jobs", project_id, dict(params or {})))
        return self.jobs.get(project_id, [])

    def get_pipeline_jobs(self, project_id, pipeline_id, params=None):
        self.calls.append(
            ("pipeline_jobs", project_id, pipeline_id, dict(params or {}))
        )
        return self.pipeline_jobs.get((project_id, pipeline_id), [])

    def get_project_branches(self, project_id, params=None):
        self.calls.append(("branches", project_id, dict(params or {})))
        return self.branches.get(project_id, [])

    def get_project_commits(self, project_id, params=None):
        self.calls.append(("commits", project_id, dict(params or {})))
        return self.commits.get(project_id, [])


PROJECT = {
    "id": 42,
    "name": "Platform Analytics",
    "path": "platform-analytics",
    "path_with_namespace": "platform/platform-analytics",
    "namespace": {"id": 7, "full_path": "platform", "kind": "group"},
    "web_url": "https://gitlab.example/platform/platform-analytics",
    "http_url_to_repo": "https://gitlab.example/platform/platform-analytics.git",
    "visibility": "internal",
    "created_at": "2025-01-01T00:00:00Z",
    "last_activity_at": "2026-07-20T10:00:00Z",
    "topics": ["analytics", "automation"],
    "statistics": {
        "repository_size": 1024,
        "storage_size": 4096,
        "job_artifacts_size": 2048,
    },
    "open_issues_count": 3,
    "last_pipeline": {"status": "success", "updated_at": "2026-07-20T09:00:00Z"},
}

PIPELINE = {
    "id": 88,
    "iid": 5,
    "status": "failed",
    "source": "push",
    "ref": "main",
    "sha": "abc123",
    "created_at": "2026-07-20T09:00:00Z",
    "duration": 73,
    "user": {"id": 9, "name": "Ada", "username": "ada"},
}

JOB = {
    "id": 501,
    "name": "build",
    "stage": "build",
    "status": "success",
    "ref": "main",
    "created_at": "2026-07-20T09:00:00Z",
    "finished_at": "2026-07-20T09:03:00Z",
    "artifacts_expire_at": "2026-08-20T09:03:00Z",
    "web_url": "https://gitlab.example/platform/app/-/jobs/501",
    "pipeline": {"id": 88, "status": "success", "ref": "main", "sha": "abc123"},
    "artifacts": [
        {
            "file_type": "archive",
            "file_format": "zip",
            "filename": "artifacts.zip",
            "size": 1200,
        },
        {"file_type": "junit", "file_format": "gzip", "size": 300},
    ],
    # This is the same archive represented by the first artifacts[] entry.
    "artifacts_file": {"filename": "artifacts.zip", "size": 1200},
}

BRANCH = {
    "name": "main",
    "default": True,
    "protected": True,
    "merged": False,
    "web_url": "https://gitlab.example/platform/app/-/tree/main",
    "commit": {
        "id": "abc123",
        "short_id": "abc123",
        "title": "Add analytics",
        "message": "Add analytics\n",
        "author_name": "Ada",
        "author_email": "ada@example.test",
        "committed_date": "2026-07-20T08:00:00Z",
    },
}


class NormalizerTests(unittest.TestCase):
    def test_project_normalizer_flattens_namespace_and_statistics(self):
        record = normalize_project(PROJECT)

        self.assertEqual(record["project_id"], 42)
        self.assertEqual(record["namespace"], "platform")
        self.assertEqual(record["repository_size_bytes"], 1024)
        self.assertEqual(record["artifact_size_bytes"], 2048)
        self.assertEqual(record["last_pipeline_status"], "success")
        json.dumps(record)

    def test_pipeline_normalizer_includes_project_and_user_context(self):
        record = normalize_pipeline(
            PIPELINE, project_id=42, project_path="platform/app"
        )

        self.assertEqual(record["pipeline_id"], 88)
        self.assertEqual(record["project_path"], "platform/app")
        self.assertEqual(record["duration_seconds"], 73)
        self.assertEqual(record["user_username"], "ada")

    def test_job_and_artifact_normalizers_flatten_without_archive_duplicate(self):
        job = normalize_job(JOB, project_id=42)
        artifacts = normalize_artifacts(JOB, project_id=42)

        self.assertEqual(job["artifact_count"], 2)
        self.assertEqual(job["artifact_size_bytes"], 1500)
        self.assertEqual(len(artifacts), 2)
        self.assertEqual(artifacts[0]["filename"], "artifacts.zip")
        self.assertEqual(artifacts[0]["pipeline_id"], 88)
        self.assertTrue(artifacts[0]["download_url"].endswith("/artifacts/download"))

        fallback = dict(JOB)
        fallback["id"] = 502
        fallback["artifacts"] = []
        fallback["artifacts_file"] = {"filename": "only.zip", "size": 99}
        fallback_artifacts = normalize_artifacts(fallback, project_id=42)
        self.assertEqual(len(fallback_artifacts), 1)
        self.assertEqual(fallback_artifacts[0]["artifact_size_bytes"], 99)

    def test_branch_and_commit_normalizers_capture_head_activity(self):
        branch = normalize_branch(BRANCH, project_id=42)
        commit = normalize_commit(
            {**BRANCH["commit"], "stats": {"additions": 4, "deletions": 1, "total": 5}},
            project_id=42,
        )

        self.assertEqual(branch["branch_name"], "main")
        self.assertEqual(branch["last_commit_at"], "2026-07-20T08:00:00Z")
        self.assertEqual(commit["commit_id"], "abc123")
        self.assertEqual(commit["total_changes"], 5)


class CollectorTests(unittest.TestCase):
    def test_project_collector_calls_group_endpoint_and_persists_json(self):
        fake = FakeGitLabClient()
        fake.projects = [PROJECT]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "raw" / "projects.json"
            collector = GitLabCollector(fake, output)

            records = collector.collect_projects(
                group_id="platform/team", archived=False, membership=True
            )

            self.assertEqual(records[0]["project_id"], 42)
            call = fake.calls[0]
            self.assertEqual(call[1], "groups/platform%2Fteam/projects")
            self.assertIs(call[2]["statistics"], True)
            self.assertIs(call[2]["include_subgroups"], True)
            self.assertIs(call[2]["archived"], False)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), records)

    def test_pipeline_collector_collects_multiple_projects_and_alias(self):
        fake = FakeGitLabClient()
        fake.pipelines = {42: [PIPELINE], 43: [{**PIPELINE, "id": 89}]}
        collector = PipelineCollector(fake)

        records = collector.collect_pipelines(
            [PROJECT, {"id": 43, "path_with_namespace": "platform/other"}],
            status="failed",
        )

        self.assertEqual([record["pipeline_id"] for record in records], [88, 89])
        self.assertEqual(records[0]["project_path"], "platform/platform-analytics")
        self.assertEqual(fake.calls[0][2], {"status": "failed"})
        self.assertEqual(collector.collect(42)[0]["pipeline_id"], 88)

    def test_artifact_collector_flattens_jobs_and_can_filter_by_pipeline(self):
        fake = FakeGitLabClient()
        fake.jobs = {42: [JOB, {**JOB, "id": 502, "artifacts": [], "artifacts_file": {}}]}
        fake.pipeline_jobs = {(42, 88): [JOB]}
        collector = ArtifactCollector(fake)

        records = collector.collect_artifacts(42)
        pipeline_records = collector.collect_project_artifacts(42, pipeline_id=88)
        jobs = collector.collect_jobs(42)

        self.assertEqual(len(records), 2)
        self.assertEqual(len(pipeline_records), 2)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[1]["artifact_count"], 0)
        self.assertIn(("pipeline_jobs", 42, 88, {}), fake.calls)

    def test_artifact_collector_optionally_keeps_jobs_without_artifacts(self):
        fake = FakeGitLabClient()
        fake.jobs = {
            42: [{**JOB, "id": 502, "artifacts": [], "artifacts_file": {}}]
        }

        records = ArtifactCollector(fake).collect_artifacts(
            42, include_jobs_without_artifacts=True
        )

        self.assertEqual(records[0]["artifact_id"], None)
        self.assertEqual(records[0]["artifact_size_bytes"], 0)

    def test_branch_collector_collects_branches_and_commits_and_persists(self):
        fake = FakeGitLabClient()
        fake.branches = {42: [BRANCH]}
        fake.commits = {
            42: [{**BRANCH["commit"], "stats": {"additions": 2, "deletions": 1, "total": 3}}]
        }
        with tempfile.TemporaryDirectory() as directory:
            branch_path = Path(directory) / "branches.json"
            commit_path = Path(directory) / "commits.json"
            collector = BranchCollector(
                fake, branch_path, commits_output_path=commit_path
            )

            branches = collector.collect_branches(PROJECT, search="main")
            commits = collector.collect_commits(
                PROJECT, ref_name="main", since="2026-01-01T00:00:00Z"
            )

            self.assertEqual(branches[0]["commit_id"], "abc123")
            self.assertEqual(commits[0]["total_changes"], 3)
            self.assertEqual(json.loads(branch_path.read_text()), branches)
            self.assertEqual(json.loads(commit_path.read_text()), commits)
            self.assertEqual(fake.calls[0][2], {"search": "main"})
            self.assertEqual(fake.calls[1][2]["ref_name"], "main")
            self.assertIs(fake.calls[1][2]["with_stats"], True)


if __name__ == "__main__":
    unittest.main()
