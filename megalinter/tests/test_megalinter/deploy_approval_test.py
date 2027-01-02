import os
import unittest

import yaml
from megalinter import utilstest

WORKFLOWS_DIR = os.path.join(utilstest.get_root_dir(), ".github", "workflows")
# Workflow -> protected environment that a maintainer approves
DOCKER_DEPLOYMENTS = {
    "deploy-BETA.yml": "beta",
    "deploy-BETA-flavors.yml": "beta",
    "deploy-BETA-linters.yml": "beta",
    "deploy-RELEASE.yml": "release",
    "deploy-RELEASE-flavors.yml": "release",
    "deploy-RELEASE-linters.yml": "release",
}
# These jobs only start a publishing workflow, which asks for its own approval
DISPATCH_JOBS = {"publish_runner", "publish_pypi"}
# npm and PyPI know these workflows by their file name and their environment
OIDC_PUBLISHERS = ("deploy-mega-linter-runner.yml", "deploy-megalinter-pypi.yml")


def read_workflow(name):
    with open(os.path.join(WORKFLOWS_DIR, name), encoding="utf-8") as file:
        return yaml.safe_load(file)


def get_needs(job):
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else needs


def get_ancestors(jobs, name):
    ancestors = set()
    to_visit = get_needs(jobs[name])
    while to_visit:
        parent = to_visit.pop()
        if parent not in ancestors:
            ancestors.add(parent)
            to_visit = to_visit + get_needs(jobs[parent])
    return ancestors


class deploy_approval_test(unittest.TestCase):
    def test_one_approval_by_run(self):
        for name, environment in DOCKER_DEPLOYMENTS.items():
            with self.subTest(workflow=name):
                environments = {
                    job_name: job["environment"]
                    for job_name, job in read_workflow(name)["jobs"].items()
                    if "environment" in job
                }
                self.assertEqual({"approve": {"name": environment}}, environments)

    def test_nothing_is_published_without_the_approval(self):
        for name in DOCKER_DEPLOYMENTS:
            jobs = read_workflow(name)["jobs"]
            writers = [
                job_name
                for job_name, job in jobs.items()
                if "write" in (job.get("permissions") or {}).values()
                and job_name not in DISPATCH_JOBS
            ]
            self.assertGreater(len(writers), 0)
            for job_name in writers:
                with self.subTest(workflow=name, job=job_name):
                    self.assertIn("approve", get_ancestors(jobs, job_name))

    # A rejected approval skips the builds: a job running after a failure must check it
    def test_rejection_skips_the_jobs_that_run_after_a_failure(self):
        for name in DOCKER_DEPLOYMENTS:
            for job_name, job in read_workflow(name)["jobs"].items():
                condition = str(job.get("if", ""))
                if "cancelled()" not in condition and "always()" not in condition:
                    continue
                for parent in get_needs(job):
                    with self.subTest(workflow=name, job=job_name, needs=parent):
                        self.assertRegex(
                            condition,
                            rf"needs\.{parent}\.result (!= 'skipped'|== 'success')",
                        )

    # The environment of a job is in its OIDC token: npm and PyPI refuse another one
    def test_oidc_publishers_keep_their_environment(self):
        for name in OIDC_PUBLISHERS:
            with self.subTest(workflow=name):
                publishers = [
                    job["environment"]["name"]
                    for job in read_workflow(name)["jobs"].values()
                    if (job.get("permissions") or {}).get("id-token") == "write"
                ]
                self.assertEqual(["release-runner"], publishers)
        for name in DOCKER_DEPLOYMENTS:
            with self.subTest(workflow=name):
                workflow = read_workflow(name)
                for owner in [workflow, *workflow["jobs"].values()]:
                    self.assertNotIn("id-token", owner.get("permissions") or {})
