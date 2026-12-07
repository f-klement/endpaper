/**
 * @vitest-environment node
 */

/**
 * The run's file order keeps each environment's files together, and the
 * pool retires a worker after its share of files.
 *
 * Driven in process over files on disk, since the sequencer reads each file's
 * docblock and the default order reads its size. What the order buys, a worker
 * kept rather than restarted, is the pool's and was measured on whole runs.
 * The pool's worker is asked directly whether it takes the next file, never
 * started, since the memory a retirement saves is a whole run's to measure.
 */

import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";
import type {
  PoolOptions,
  PoolTask,
  TestSpecification,
  Vitest,
  WorkerRequest,
} from "vitest/node";

import EnvironmentOrder, {
  recycledForks,
} from "../../scripts/environmentOrder";

type Environment = PoolOptions["environment"];

const dirs: string[] = [];

afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true });
});

function directory() {
  const dir = mkdtempSync(join(tmpdir(), "environment-order-"));
  dirs.push(dir);
  return dir;
}

/**
 * A test file of `size` bytes whose docblock names `environment`, if any,
 * through the `pragma` runner's spelling.
 */
function spec(
  dir: string,
  name: string,
  size: number,
  environment?: string,
  pragma: "vitest" | "jest" = "vitest",
) {
  const head = environment
    ? `/**\n * @${pragma}-environment ${environment}\n */\n`
    : "";
  const moduleId = join(dir, name);
  writeFileSync(moduleId, head.padEnd(size, " "));
  return {
    moduleId,
    project: {
      name: "",
      config: {
        environment: "happy-dom",
        isolate: false,
        sequence: { groupOrder: 0 },
      },
    },
  } as unknown as TestSpecification;
}

/**
 * The names of `files` in the order the sequencer gives the run.
 *
 * Bound rather than called as `.sort(`, because the linter reads any such
 * call as an array's and counts it against the `unicorn/no-array-sort`
 * backlog; this one is a sequencer's.
 */
async function order(
  files: TestSpecification[],
  sequence = { shuffle: false, seed: 0 },
): Promise<string[]> {
  const ctx = {
    cache: { getTestSpecificationResult: () => undefined },
    config: { sequence },
  };
  const sequencer = new EnvironmentOrder(ctx as unknown as Vitest);
  const sort = sequencer.sort.bind(sequencer);
  const sorted = await sort(files);
  return sorted.map((s) => s.moduleId.slice(s.moduleId.lastIndexOf("/") + 1));
}

describe("the order the run takes its files in", () => {
  it("keeps each environment together, smallest group first", async () => {
    const dir = directory();
    const files = [
      spec(dir, "a", 5000, "node"),
      spec(dir, "b", 4000),
      spec(dir, "c", 3000, "node"),
      spec(dir, "d", 2500, "jsdom"),
      spec(dir, "e", 2000),
      spec(dir, "f", 1000),
    ];

    expect(await order(files)).toEqual(["d", "a", "c", "b", "e", "f"]);
  });

  it("puts a file naming the default environment with the files naming none", async () => {
    const dir = directory();
    const files = [
      spec(dir, "a", 5000, "happy-dom"),
      spec(dir, "b", 4000),
      spec(dir, "c", 3000, "node"),
    ];

    expect(await order(files)).toEqual(["c", "a", "b"]);
  });

  it("reads a jest environment pragma as vitest does", async () => {
    const dir = directory();
    const files = [
      spec(dir, "a", 5000, "node", "jest"),
      spec(dir, "b", 4000),
      spec(dir, "c", 3000),
      spec(dir, "d", 2000, "node"),
      spec(dir, "e", 1000),
    ];

    expect(await order(files)).toEqual(["a", "d", "b", "c", "e"]);
  });

  it("shuffles inside each group by the run's seed when asked", async () => {
    const dir = directory();
    const files = [
      spec(dir, "a", 7000, "node"),
      ...["b", "c", "d", "e", "f", "g"].map((name, i) =>
        spec(dir, name, 6000 - i * 500),
      ),
    ];
    const shuffle = { shuffle: true, seed: 7 };

    const first = await order(files, shuffle);
    const again = await order(files, shuffle);

    expect(first[0]).toBe("a");
    expect(first.slice(1).toSorted()).toEqual(["b", "c", "d", "e", "f", "g"]);
    expect(first.slice(1)).not.toEqual(["b", "c", "d", "e", "f", "g"]);
    expect(again).toEqual(first);
  });
});

const HAPPY: Environment = { name: "happy-dom", options: null };

/**
 * A pool worker as `recycledForks` makes it, in `environment`, with a fork
 * that accepts every message: the worker is never started, and what is under
 * test is only whether it takes the next file.
 */
function worker(files: number, environment: Environment) {
  const options = {
    distPath: tmpdir(),
    method: "run",
    project: {
      vitest: {
        logger: { outputStream: process.stdout, errorStream: process.stderr },
      },
    },
    environment,
    execArgv: [],
    env: {},
  } as unknown as PoolOptions;
  const made = recycledForks(files).createPoolWorker(options);
  // vitest's own field for the child process; a stub so `send` reaches it.
  Object.assign(made, { _fork: { send: () => undefined } });
  return made;
}

/** A pool task asking for `environment`. */
function task(environment: Environment) {
  return { context: { environment } } as unknown as PoolTask;
}

/** The request that hands a worker one test file to run. */
function run(file: string) {
  return {
    __vitest_worker_request__: true,
    type: "run",
    context: { files: [{ filepath: file }], environment: HAPPY },
  } as unknown as WorkerRequest;
}

describe("the pool that retires a worker", () => {
  it("names itself as the pool it was configured as", () => {
    expect(worker(1, HAPPY).name).toBe(recycledForks(1).name);
  });

  it("takes files of its own environment until it has run its share", () => {
    const pooled = worker(2, HAPPY);

    pooled.send(run("a"));
    const afterOne = pooled.canReuse?.(task(HAPPY));
    pooled.send(run("b"));
    const afterTwo = pooled.canReuse?.(task(HAPPY));

    expect([afterOne, afterTwo]).toEqual([true, false]);
  });

  it("never takes a file of another environment or other options", () => {
    const pooled = worker(10, HAPPY);

    expect([
      pooled.canReuse?.(task({ name: "node", options: null })),
      pooled.canReuse?.(task({ name: "happy-dom", options: { url: "x" } })),
    ]).toEqual([false, false]);
  });
});
