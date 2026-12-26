import assert from "assert";
import fs from "fs";
import os from "os";
import path from "path";
import { DashboardUploader } from "../lib/upload-dashboards.js";

describe("Dashboards upload", () => {
  const realFetch = globalThis.fetch;
  let folder;
  let calls;

  beforeEach(() => {
    folder = fs.mkdtempSync(path.join(os.tmpdir(), "ml-dashboards-"));
    calls = [];
  });

  afterEach(() => {
    globalThis.fetch = realFetch;
    fs.rmSync(folder, { recursive: true, force: true });
  });

  // No service is called: the answers are the ones given
  function upload(provider, content, answers, env) {
    const file = "dashboard.json";
    fs.writeFileSync(
      path.join(folder, "manifest.json"),
      JSON.stringify({ dashboards: [{ provider, file }] }),
    );
    fs.writeFileSync(path.join(folder, file), content);
    globalThis.fetch = async (url, options) => {
      calls.push({ url, ...options });
      const [status, body] = answers[calls.length - 1];
      return new Response(
        typeof body === "string" ? body : JSON.stringify(body),
        { status },
      );
    };
    return new DashboardUploader(provider, {
      env: { MEGALINTER_DASHBOARDS_DIR: folder, ...env },
    }).run();
  }

  const elasticEnv = { KIBANA_URL: "https://kibana/", ELASTIC_API_KEY: "key" };
  const newRelicEnv = { NEW_RELIC_API_KEY: "key", NEW_RELIC_ACCOUNT_ID: "1" };
  const newRelicDashboard = JSON.stringify({ name: "MegaLinter", pages: [] });
  const noDashboard = {
    data: { actor: { entitySearch: { results: { entities: [] } } } },
  };

  it("uploads to Kibana", async () => {
    const answer = { success: true, successCount: 3 };
    assert.deepStrictEqual(
      await upload("elastic", "{}", [[200, answer]], elasticEnv),
      ["3 saved objects"],
    );
    assert.match(calls[0].url, /^https:\/\/kibana\/api\/saved_objects/);
  });

  it("fails when Kibana refuses objects", async () => {
    const errors = [{ id: "x", error: { type: "missing_references" } }];
    const answer = { success: false, successCount: 0, errors };
    await assert.rejects(
      upload("elastic", "{}", [[200, answer]], elasticEnv),
      /missing_references/,
    );
  });

  it("creates the New Relic dashboard", async () => {
    const entityResult = { guid: "abc", name: "MegaLinter", pages: [] };
    assert.deepStrictEqual(
      await upload(
        "newrelic",
        newRelicDashboard,
        [
          [200, noDashboard],
          [200, { data: { dashboardCreate: { entityResult, errors: null } } }],
        ],
        newRelicEnv,
      ),
      ["abc"],
    );
    assert.match(calls[1].body, /dashboardCreate/);
  });

  // The search finds nothing with a refused key: going on would create the dashboard again
  it("stops when New Relic refuses the search", async () => {
    const answer = { data: null, errors: [{ message: "Invalid API key" }] };
    await assert.rejects(
      upload("newrelic", newRelicDashboard, [[200, answer]], newRelicEnv),
      /Invalid API key/,
    );
    assert.strictEqual(calls.length, 1);
  });

  it("fails when New Relic refuses the dashboard", async () => {
    for (const answer of [
      { data: { dashboardCreate: null }, errors: [{ message: "Forbidden" }] },
      { data: { dashboardCreate: { errors: [{ description: "Forbidden" }] } } },
      { data: { dashboardCreate: null } },
    ]) {
      calls = [];
      await assert.rejects(
        upload(
          "newrelic",
          newRelicDashboard,
          [
            [200, noDashboard],
            [200, answer],
          ],
          newRelicEnv,
        ),
        /Forbidden|no dashboard in the answer/,
      );
    }
  });

  it("fails when New Relic refuses the links between the pages", async () => {
    const pageName = "Repository detail";
    const marker = "__REPOSITORY_DETAIL_PAGE_GUID__";
    const dashboard = JSON.stringify({
      name: "MegaLinter",
      pages: [{ name: pageName, widgets: [{ linkedEntityGuids: [marker] }] }],
    });
    const entityResult = {
      guid: "abc",
      pages: [{ guid: "page1", name: pageName }],
    };
    await assert.rejects(
      upload(
        "newrelic",
        dashboard,
        [
          [200, noDashboard],
          [200, { data: { dashboardCreate: { entityResult } } }],
          [
            200,
            {
              data: { dashboardUpdate: null },
              errors: [{ message: "Denied" }],
            },
          ],
        ],
        newRelicEnv,
      ),
      /Denied/,
    );
    assert.strictEqual(calls.length, 3);
    assert.match(calls[2].body, /"linkedEntityGuids":\["page1"\]/);
  });

  it("fails when the service answers with a page that is not JSON", async () => {
    const loginPage = [200, "<html>Sign in</html>"];
    for (const [provider, env] of [
      ["grafana", { GRAFANA_URL: "https://grafana/", GRAFANA_TOKEN: "key" }],
      ["datadog", { DD_BEARER_TOKEN: "key" }],
      ["elastic", elasticEnv],
      ["newrelic", newRelicEnv],
    ]) {
      calls = [];
      await assert.rejects(
        upload(provider, newRelicDashboard, [loginPage, loginPage], env),
        /not JSON \(200\): <html>Sign in/,
      );
    }
  });
});
