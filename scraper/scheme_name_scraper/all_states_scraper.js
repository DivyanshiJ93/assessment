import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const WORKER_COUNT = Math.max(
  1,
  Number.parseInt(process.env.WORKER_COUNT || "5", 10),
);
const HEADLESS = process.env.HEADLESS !== "false";
const DEFAULT_SCRAPE_MODE = "fast";
const RUN_STAMP = new Date().toISOString().replace(/[:.]/g, "-");
const TARGET_URL_BASE = "https://www.myscheme.gov.in/search/state/";
const DATA_DIR = path.join(__dirname, "..", "data");
const LOG_DIR = path.join(__dirname, "..", "logs");
const SCRIPT_PATH = fileURLToPath(import.meta.url);
const SORT_BY_NAME_ASC_VALUE = "schemename-asc";
const SCHEME_CARD_SELECTOR = 'h2[id^="scheme-name-"] a';
const TAB_LABELS = {
  state: "State Schemes",
  central: "Central Schemes",
};

const SCRAPE_MODE_CONFIGS = {
  fast: {
    SCROLL_STABILIZE_DELAY_MS: 50,
    TAB_SWITCH_STABILIZE_DELAY_MS: 180,
    SORT_STABILIZE_DELAY_MS: 300,
    PAGE_CHANGE_DELAY_MS: 25,
    CONTENT_STABILITY_CHECK_DELAY_MS: 30,
    CONTENT_STABILITY_MAX_CHECKS: 2,
    PAGE_TRANSITION_TIMEOUT_MS: 6000,
    MIN_PAGE_CYCLE_MS: 250,
    SCHEME_CONTENT_TIMEOUT_MS: 15000,
    EXTRA_CARD_WAIT_AFTER_COUNT_MS: 3000,
    ZERO_SCHEME_REFRESH_RETRIES: 1,
    ZERO_SCHEME_GRACE_WAIT_MS: 2000,
    ENSURE_STATE_TAB_TIMEOUT_MS: 8000,
    DEFAULT_NAVIGATION_TIMEOUT_MS: 15000,
  },
  medium: {
    SCROLL_STABILIZE_DELAY_MS: 120,
    TAB_SWITCH_STABILIZE_DELAY_MS: 180,
    SORT_STABILIZE_DELAY_MS: 250,
    PAGE_CHANGE_DELAY_MS: 150,
    CONTENT_STABILITY_CHECK_DELAY_MS: 100,
    CONTENT_STABILITY_MAX_CHECKS: 3,
    PAGE_TRANSITION_TIMEOUT_MS: 15000,
    MIN_PAGE_CYCLE_MS: 500,
    SCHEME_CONTENT_TIMEOUT_MS: 30000,
    EXTRA_CARD_WAIT_AFTER_COUNT_MS: 8000,
    ZERO_SCHEME_REFRESH_RETRIES: 2,
    ZERO_SCHEME_GRACE_WAIT_MS: 5000,
    ENSURE_STATE_TAB_TIMEOUT_MS: 15000,
    DEFAULT_NAVIGATION_TIMEOUT_MS: 30000,
  },
  slow: {
    SCROLL_STABILIZE_DELAY_MS: 180,
    TAB_SWITCH_STABILIZE_DELAY_MS: 250,
    SORT_STABILIZE_DELAY_MS: 350,
    PAGE_CHANGE_DELAY_MS: 200,
    CONTENT_STABILITY_CHECK_DELAY_MS: 120,
    CONTENT_STABILITY_MAX_CHECKS: 4,
    PAGE_TRANSITION_TIMEOUT_MS: 12000,
    MIN_PAGE_CYCLE_MS: 650,
    SCHEME_CONTENT_TIMEOUT_MS: 35000,
    EXTRA_CARD_WAIT_AFTER_COUNT_MS: 10000,
    ZERO_SCHEME_REFRESH_RETRIES: 3,
    ZERO_SCHEME_GRACE_WAIT_MS: 6000,
    ENSURE_STATE_TAB_TIMEOUT_MS: 20000,
    DEFAULT_NAVIGATION_TIMEOUT_MS: 40000,
  },
};

let CONFIG = SCRAPE_MODE_CONFIGS[DEFAULT_SCRAPE_MODE];

const STATE_JOBS = [
  { name: "Lakshadweep", fileSlug: "lakshadweep" },
  { name: "Odisha", fileSlug: "odisha" },
  { name: "Tamil Nadu", fileSlug: "tamil_nadu" },
];

function normalizeText(value) {
  return (value || "").replace(/\s+/g, " ").trim();
}

function normalizeForMatch(value) {
  return normalizeText(value)
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function normalizeStateNameForUrl(value) {
  return normalizeText(value)
    .replace(/\bAnd\b/g, "and")
    .replace(/\bOf\b/g, "of")
    .replace(/\bThe\b/g, "the");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function enforceMinimumCycle(startedAtMs, minimumDurationMs) {
  const elapsedMs = Date.now() - startedAtMs;
  const remainingMs = minimumDurationMs - elapsedMs;
  if (remainingMs > 0) {
    await sleep(remainingMs);
  }
}

function ensureDirectory(dirPath) {
  fs.mkdirSync(dirPath, { recursive: true });
}

function buildSearchUrl(stateName) {
  return `${TARGET_URL_BASE}${encodeURIComponent(
    normalizeStateNameForUrl(stateName),
  )}`;
}

function writeLog(logFilePath, message) {
  ensureDirectory(path.dirname(logFilePath));
  fs.appendFileSync(
    logFilePath,
    `${new Date().toISOString()} ${message}\n`,
    "utf8",
  );
}

function createStateLogger(logFilePath, prefix) {
  return (message) => {
    const formatted = `${prefix} ${message}`;
    console.log(formatted);
    writeLog(logFilePath, formatted);
  };
}

function splitJobsRoundRobin(items, workerCount) {
  const buckets = Array.from({ length: workerCount }, () => []);
  items.forEach((item, index) => {
    buckets[index % workerCount].push(item);
  });
  return buckets;
}

function parseArgs(argv) {
  const parsed = {
    worker: false,
    workerIndex: 0,
    workerCount: WORKER_COUNT,
    mode: DEFAULT_SCRAPE_MODE,
  };

  for (const arg of argv) {
    if (arg === "--worker") {
      parsed.worker = true;
      continue;
    }

    if (arg.startsWith("--worker-index=")) {
      parsed.workerIndex = Number.parseInt(arg.split("=")[1], 10);
      continue;
    }

    if (arg.startsWith("--worker-count=")) {
      parsed.workerCount = Number.parseInt(arg.split("=")[1], 10);
      continue;
    }

    if (arg === "--mode" && argv[argv.indexOf(arg) + 1]) {
      const modeValue = argv[argv.indexOf(arg) + 1].toLowerCase();
      if (SCRAPE_MODE_CONFIGS[modeValue]) {
        parsed.mode = modeValue;
      }
      continue;
    }

    if (arg.startsWith("--mode=")) {
      const modeValue = arg.split("=")[1].toLowerCase();
      if (SCRAPE_MODE_CONFIGS[modeValue]) {
        parsed.mode = modeValue;
      }
    }
  }

  return parsed;
}

function parseModeFromArgs(argv) {
  const args = argv.slice(2);

  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];

    if (arg === "--mode" && args[index + 1]) {
      const modeValue = args[index + 1].toLowerCase();
      if (SCRAPE_MODE_CONFIGS[modeValue]) {
        return modeValue;
      }
      continue;
    }

    if (arg.startsWith("--mode=")) {
      const modeValue = arg.slice("--mode=".length).toLowerCase();
      if (SCRAPE_MODE_CONFIGS[modeValue]) {
        return modeValue;
      }
    }
  }

  return DEFAULT_SCRAPE_MODE;
}

async function launchBrowser() {
  return puppeteer.launch({
    headless: HEADLESS ? "new" : false,
    defaultViewport: { width: 1440, height: 900 },
  });
}

async function ensureTabReady(page) {
  await page.waitForSelector("span", {
    timeout: CONFIG.ENSURE_STATE_TAB_TIMEOUT_MS,
  });
}

async function setSortByNameAsc(page) {
  await page.evaluate((sortValue) => {
    const select = document.querySelector('select[aria-label="Sort by"]');
    if (!select) return;

    const hasOption = Array.from(select.options).some(
      (option) => option.value === sortValue,
    );
    if (!hasOption) return;

    if (select.value !== sortValue) {
      select.value = sortValue;
      select.dispatchEvent(new Event("input", { bubbles: true }));
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }, SORT_BY_NAME_ASC_VALUE);
}

async function getRenderedSchemeSnapshot(page) {
  return page.evaluate(() => {
    const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();

    const pagination = Array.from(document.querySelectorAll("ul")).find(
      (ul) => {
        const listItems = Array.from(ul.querySelectorAll("li"));
        return (
          listItems.some((li) => /^\d+$/.test((li.textContent || "").trim())) &&
          ul.querySelector("svg")
        );
      },
    );

    const activePage = pagination
      ? Array.from(pagination.querySelectorAll("li")).find((li) => {
          const text = (li.textContent || "").trim();
          return /^\d+$/.test(text) && /bg-green-700/.test(li.className);
        })
      : null;

    const pageNumber = activePage
      ? Number.parseInt(activePage.textContent.trim(), 10)
      : null;

    const cards = Array.from(
      document.querySelectorAll('h2[id^="scheme-name-"] a'),
    );
    const items = cards.map((node) => {
      const href = node.getAttribute("href") || "";
      const name = normalize(node.textContent || "");
      return `${href}|${name}`;
    });

    return {
      pageNumber: Number.isNaN(pageNumber) ? null : pageNumber,
      itemCount: items.length,
      signature: items.join("||"),
    };
  });
}

async function waitForStableRenderedSchemes(page) {
  let previous = await getRenderedSchemeSnapshot(page);

  for (
    let attempt = 0;
    attempt < CONFIG.CONTENT_STABILITY_MAX_CHECKS;
    attempt += 1
  ) {
    await sleep(CONFIG.CONTENT_STABILITY_CHECK_DELAY_MS);
    const current = await getRenderedSchemeSnapshot(page);

    if (
      current.itemCount > 0 &&
      current.signature.length > 0 &&
      current.signature === previous.signature
    ) {
      return current;
    }

    previous = current;
  }

  return previous;
}

async function waitForCardsOrSchemeCountBanner(page, timeoutMs) {
  await page.waitForFunction(
    (cardSelector) => {
      if (document.querySelector(cardSelector)) {
        return true;
      }

      const pageText = (document.body?.innerText || "").replace(/\s+/g, " ");
      return /we found\s+\d+\s+schemes\s+based on your preferences/i.test(
        pageText,
      );
    },
    { timeout: timeoutMs },
    SCHEME_CARD_SELECTOR,
  );

  return page.evaluate((cardSelector) => {
    const hasCards = !!document.querySelector(cardSelector);
    const pageText = (document.body?.innerText || "").replace(/\s+/g, " ");
    const match = pageText.match(
      /we found\s+(\d+)\s+schemes\s+based on your preferences/i,
    );
    const foundCount = match ? Number.parseInt(match[1], 10) : null;

    return {
      hasCards,
      foundCount: Number.isNaN(foundCount) ? null : foundCount,
    };
  }, SCHEME_CARD_SELECTOR);
}

async function waitForLateRenderAfterZeroBanner(page, timeoutMs) {
  try {
    await page.waitForFunction(
      (cardSelector) => {
        if (document.querySelector(cardSelector)) {
          return true;
        }

        const pageText = (document.body?.innerText || "").replace(/\s+/g, " ");
        const match = pageText.match(
          /we found\s+(\d+)\s+schemes\s+based on your preferences/i,
        );
        if (!match) return false;

        const foundCount = Number.parseInt(match[1], 10);
        return !Number.isNaN(foundCount) && foundCount > 0;
      },
      { timeout: timeoutMs },
      SCHEME_CARD_SELECTOR,
    );
  } catch {
    // Grace window elapsed; caller can decide whether to refresh.
  }

  return page.evaluate((cardSelector) => {
    const hasCards = !!document.querySelector(cardSelector);
    const pageText = (document.body?.innerText || "").replace(/\s+/g, " ");
    const match = pageText.match(
      /we found\s+(\d+)\s+schemes\s+based on your preferences/i,
    );
    const foundCount = match ? Number.parseInt(match[1], 10) : null;

    return {
      hasCards,
      foundCount: Number.isNaN(foundCount) ? null : foundCount,
    };
  }, SCHEME_CARD_SELECTOR);
}

async function recoverFromTransientZeroResult(page, tabLabel) {
  let contentState = await waitForCardsOrSchemeCountBanner(
    page,
    CONFIG.SCHEME_CONTENT_TIMEOUT_MS,
  );

  for (
    let attempt = 1;
    attempt <= CONFIG.ZERO_SCHEME_REFRESH_RETRIES &&
    !contentState.hasCards &&
    contentState.foundCount === 0;
    attempt += 1
  ) {
    console.log(
      `${tabLabel}: saw 0 schemes banner, waiting ${CONFIG.ZERO_SCHEME_GRACE_WAIT_MS}ms for auto render before refresh...`,
    );

    contentState = await waitForLateRenderAfterZeroBanner(
      page,
      CONFIG.ZERO_SCHEME_GRACE_WAIT_MS,
    );

    if (contentState.hasCards || contentState.foundCount > 0) {
      break;
    }

    console.log(
      `${tabLabel}: saw 0 schemes banner on load, refreshing (${attempt}/${CONFIG.ZERO_SCHEME_REFRESH_RETRIES})...`,
    );

    await page.reload({ waitUntil: "networkidle2" });
    await ensureTabReady(page);
    await clickTab(page, tabLabel);
    await sleep(CONFIG.TAB_SWITCH_STABILIZE_DELAY_MS);

    contentState = await waitForCardsOrSchemeCountBanner(
      page,
      CONFIG.SCHEME_CONTENT_TIMEOUT_MS,
    );
  }

  return contentState;
}

async function clickTab(page, tabLabel) {
  await page.waitForFunction(
    (label) => {
      const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();
      const tabs = Array.from(document.querySelectorAll("span"));
      return tabs.some((element) => {
        const text = normalize(element.textContent);
        return text === label;
      });
    },
    { timeout: CONFIG.ENSURE_STATE_TAB_TIMEOUT_MS },
    tabLabel,
  );

  const beforeSnapshot = await getRenderedSchemeSnapshot(page);

  for (let attempt = 1; attempt <= 3; attempt += 1) {
    const result = await page.evaluate((label) => {
      const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();
      const candidates = Array.from(document.querySelectorAll("span"));

      const tab = candidates.find((element) => {
        const text = normalize(element.textContent);
        return text === label;
      });

      if (!tab) return { clicked: false, reason: "tab not found" };

      const clickable =
        tab.closest("button, a, [role='button']") || tab.closest("div") || tab;

      if (!clickable) return { clicked: false, reason: "clickable not found" };

      clickable.click();
      return { clicked: true, reason: "clicked" };
    }, tabLabel);

    if (result.clicked) {
      try {
        await page.waitForFunction(
          (previousSignature) => {
            const cards = Array.from(
              document.querySelectorAll('h2[id^="scheme-name-"] a'),
            );
            const signature = cards
              .map((node) => {
                const href = node.getAttribute("href") || "";
                const text = (node.textContent || "")
                  .replace(/\s+/g, " ")
                  .trim();
                return `${href}|${text}`;
              })
              .join("||");

            return signature.length > 0 && signature !== previousSignature;
          },
          {
            timeout: CONFIG.PAGE_TRANSITION_TIMEOUT_MS,
          },
          beforeSnapshot.signature,
        );
      } catch {
        // Fall through to the normal settle path; some tabs render without changing signature immediately.
      }

      await sleep(CONFIG.TAB_SWITCH_STABILIZE_DELAY_MS);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: "auto" }));
      await sleep(CONFIG.SCROLL_STABILIZE_DELAY_MS);
      return;
    }

    if (attempt < 3) {
      await sleep(CONFIG.TAB_SWITCH_STABILIZE_DELAY_MS);
    } else {
      throw new Error(`Unable to switch to ${tabLabel}: ${result.reason}`);
    }
  }

  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "auto" }));
  await sleep(CONFIG.SCROLL_STABILIZE_DELAY_MS);
}

async function extractCurrentPageSchemes(page, level, targetLocation) {
  const contentState = await waitForCardsOrSchemeCountBanner(
    page,
    CONFIG.SCHEME_CONTENT_TIMEOUT_MS,
  );

  if (!contentState.hasCards) {
    if (contentState.foundCount === 0) {
      return [];
    }

    await page.waitForSelector(SCHEME_CARD_SELECTOR, {
      timeout: CONFIG.EXTRA_CARD_WAIT_AFTER_COUNT_MS,
    });
  }

  const targetLocationKey = normalizeForMatch(targetLocation);

  return page.evaluate(
    (currentLevel, currentTargetLocationKey) => {
      const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();

      const normalizeMatch = (value) =>
        normalize(value)
          .toLowerCase()
          .replace(/&/g, "and")
          .replace(/[^a-z0-9]+/g, " ")
          .trim();

      const cards = Array.from(
        document.querySelectorAll('h2[id^="scheme-name-"]'),
      );
      const extracted = [];

      for (const heading of cards) {
        const card = heading.closest('[role="article"]');
        if (!card) continue;

        const locationNode = card.querySelector('h2[aria-label^="Filter by "]');
        const locationText = normalize(locationNode?.textContent || "");
        if (
          currentLevel === "state" &&
          !normalizeMatch(locationText).includes(currentTargetLocationKey)
        ) {
          continue;
        }

        const linkNode = heading.querySelector("a");
        if (!linkNode) continue;

        const name = normalize(linkNode.textContent || "");
        const href = linkNode.getAttribute("href") || "";
        const slug = href.replace(/^\/schemes?\//, "").replace(/\/$/, "");

        if (name && slug) {
          extracted.push({
            name,
            slug,
            href,
            locationText,
          });
        }
      }

      return extracted;
    },
    level,
    targetLocationKey,
  );
}

async function findPaginationContainer(page) {
  return page.evaluate(() => {
    const candidates = Array.from(document.querySelectorAll("ul"));
    return candidates.find((ul) => {
      const items = Array.from(ul.querySelectorAll("li"));
      const digitCount = items.filter((li) =>
        /^\d+$/.test((li.textContent || "").trim()),
      ).length;
      const hasArrows = ul.querySelectorAll("svg").length >= 2;
      return digitCount >= 2 && hasArrows;
    })
      ? true
      : false;
  });
}

async function getCurrentPageNumber(page) {
  return page.evaluate(() => {
    const pagination = Array.from(document.querySelectorAll("ul")).find(
      (ul) => {
        const items = Array.from(ul.querySelectorAll("li"));
        const digitCount = items.filter((li) =>
          /^\d+$/.test((li.textContent || "").trim()),
        ).length;
        const hasArrows = ul.querySelectorAll("svg").length >= 2;
        return digitCount >= 2 && hasArrows;
      },
    );

    if (!pagination) return null;

    const activePage = Array.from(pagination.querySelectorAll("li")).find(
      (li) => {
        const text = (li.textContent || "").trim();
        const className = li.className || "";
        return /^\d+$/.test(text) && /bg-green-700/.test(className);
      },
    );

    if (!activePage) return null;
    const pageNum = Number.parseInt(activePage.textContent.trim(), 10);
    return Number.isNaN(pageNum) ? null : pageNum;
  });
}

async function clickNext(page) {
  return page.evaluate(() => {
    const pagination = Array.from(document.querySelectorAll("ul")).find(
      (ul) => {
        const items = Array.from(ul.querySelectorAll("li"));
        const digitCount = items.filter((li) =>
          /^\d+$/.test((li.textContent || "").trim()),
        ).length;
        const hasArrows = ul.querySelectorAll("svg").length >= 2;
        return digitCount >= 2 && hasArrows;
      },
    );

    if (!pagination) return { moved: false, reason: "pagination not found" };

    const arrows = Array.from(pagination.querySelectorAll("svg"));
    const nextIcon = arrows[arrows.length - 1];
    if (!nextIcon) return { moved: false, reason: "next icon not found" };

    const className = nextIcon.getAttribute("class") || "";
    if (
      className.includes("opacity-50") ||
      className.includes("!cursor-not-allowed")
    ) {
      return { moved: false, reason: "next disabled" };
    }

    nextIcon.dispatchEvent(
      new MouseEvent("click", { bubbles: true, cancelable: true }),
    );
    return { moved: true, reason: "clicked next" };
  });
}

async function goToNextPage(page, previousPageNumber) {
  let result = await clickNext(page);
  if (!result.moved) return false;

  try {
    await page.waitForFunction(
      (prevPageNum) => {
        const pagination = Array.from(document.querySelectorAll("ul")).find(
          (ul) => {
            const items = Array.from(ul.querySelectorAll("li"));
            const digitCount = items.filter((li) =>
              /^\d+$/.test((li.textContent || "").trim()),
            ).length;
            const hasArrows = ul.querySelectorAll("svg").length >= 2;
            return digitCount >= 2 && hasArrows;
          },
        );

        if (!pagination) return false;

        const activePage = Array.from(pagination.querySelectorAll("li")).find(
          (li) => {
            const text = (li.textContent || "").trim();
            const className = li.className || "";
            return /^\d+$/.test(text) && /bg-green-700/.test(className);
          },
        );

        if (!activePage) return false;
        const pageNum = Number.parseInt(activePage.textContent.trim(), 10);
        return !Number.isNaN(pageNum) && pageNum !== prevPageNum;
      },
      { timeout: CONFIG.PAGE_TRANSITION_TIMEOUT_MS },
      previousPageNumber,
    );
    await sleep(CONFIG.PAGE_CHANGE_DELAY_MS);
    return true;
  } catch {
    result = await clickNext(page);
    if (!result.moved) return false;

    await page.waitForFunction(
      (prevPageNum) => {
        const pagination = Array.from(document.querySelectorAll("ul")).find(
          (ul) => {
            const items = Array.from(ul.querySelectorAll("li"));
            const digitCount = items.filter((li) =>
              /^\d+$/.test((li.textContent || "").trim()),
            ).length;
            const hasArrows = ul.querySelectorAll("svg").length >= 2;
            return digitCount >= 2 && hasArrows;
          },
        );

        if (!pagination) return false;

        const activePage = Array.from(pagination.querySelectorAll("li")).find(
          (li) => {
            const text = (li.textContent || "").trim();
            const className = li.className || "";
            return /^\d+$/.test(text) && /bg-green-700/.test(className);
          },
        );

        if (!activePage) return false;
        const pageNum = Number.parseInt(activePage.textContent.trim(), 10);
        return !Number.isNaN(pageNum) && pageNum !== prevPageNum;
      },
      { timeout: CONFIG.PAGE_TRANSITION_TIMEOUT_MS },
      previousPageNumber,
    );
    await sleep(CONFIG.PAGE_CHANGE_DELAY_MS);
    return true;
  }
}

async function scrapeTabForLocation(page, stateName, tabLabel) {
  const level = tabLabel === TAB_LABELS.state ? "state" : "central";
  await clickTab(page, tabLabel);
  await sleep(CONFIG.TAB_SWITCH_STABILIZE_DELAY_MS);
  await recoverFromTransientZeroResult(page, tabLabel);

  await setSortByNameAsc(page);
  await sleep(CONFIG.SORT_STABILIZE_DELAY_MS);
  await waitForStableRenderedSchemes(page);

  const allSchemes = [];
  const pageBlocks = [];
  let pageNumber = 1;

  while (true) {
    const pageCycleStartedAtMs = Date.now();
    await waitForStableRenderedSchemes(page);

    const uiPageNumber = await getCurrentPageNumber(page);
    const currentSchemes = await extractCurrentPageSchemes(
      page,
      level,
      stateName,
    );

    allSchemes.push(...currentSchemes);

    pageBlocks.push({
      page: pageNumber,
      pageSize: currentSchemes.length,
      totalPages: 0,
      data: currentSchemes,
    });

    console.log(
      `${tabLabel} page ${pageNumber} (UI: ${uiPageNumber}): ${currentSchemes.length} schemes (running total: ${allSchemes.length})`,
    );

    await enforceMinimumCycle(pageCycleStartedAtMs, CONFIG.MIN_PAGE_CYCLE_MS);

    const moved = await goToNextPage(page, uiPageNumber);
    if (!moved) break;

    pageNumber += 1;
  }

  const totalPages = pageBlocks.length;
  return {
    uniqueCount: allSchemes.length,
    schemeNames: pageBlocks.map((block) => ({
      ...block,
      totalPages,
    })),
  };
}

async function scrapeLocation(stateJob, workerLog) {
  const browser = await launchBrowser();
  const page = await browser.newPage();
  page.setDefaultNavigationTimeout(CONFIG.DEFAULT_NAVIGATION_TIMEOUT_MS);

  const url = buildSearchUrl(stateJob.name);
  const dataFilePath = path.join(
    DATA_DIR,
    `${stateJob.fileSlug}_scheme_names.json`,
  );
  const logFilePath = path.join(LOG_DIR, stateJob.fileSlug, `${RUN_STAMP}.log`);
  const stateLog = createStateLogger(logFilePath, `[${stateJob.name}]`);

  stateLog(`Starting scrape from ${url}`);
  workerLog(`Scraping ${stateJob.name}`);

  try {
    await page.goto(url, { waitUntil: "networkidle2" });
    await ensureTabReady(page);

    const stateResult = await scrapeTabForLocation(
      page,
      stateJob.name,
      TAB_LABELS.state,
    );

    await page.goto(url, { waitUntil: "networkidle2" });
    await ensureTabReady(page);

    const centralResult = await scrapeTabForLocation(
      page,
      stateJob.name,
      TAB_LABELS.central,
    );

    const output = {
      state: stateJob.fileSlug,
      totals: {
        stateSchemes: stateResult.uniqueCount,
        centralSchemes: centralResult.uniqueCount,
        totalSchemes: stateResult.uniqueCount + centralResult.uniqueCount,
      },
      schemes: [
        {
          level: "state",
          count: stateResult.uniqueCount,
          schemeNames: stateResult.schemeNames,
        },
        {
          level: "central",
          count: centralResult.uniqueCount,
          schemeNames: centralResult.schemeNames,
        },
      ],
    };

    ensureDirectory(DATA_DIR);
    fs.writeFileSync(dataFilePath, JSON.stringify(output, null, 2), "utf8");

    stateLog(`Saved output to ${dataFilePath}`);
    workerLog(`Finished ${stateJob.name}`);
    return { ok: true, state: stateJob.name, filePath: dataFilePath };
  } catch (error) {
    stateLog(
      `Failed: ${error instanceof Error ? error.message : String(error)}`,
    );
    workerLog(`Failed ${stateJob.name}`);
    return {
      ok: false,
      state: stateJob.name,
      error: error instanceof Error ? error.message : String(error),
    };
  } finally {
    await browser.close();
  }
}

async function runWorker(workerIndex, workerCount) {
  ensureDirectory(LOG_DIR);
  const workerLogFile = path.join(
    LOG_DIR,
    "workers",
    `worker_${workerIndex + 1}_${RUN_STAMP}.log`,
  );
  const workerLog = createStateLogger(
    workerLogFile,
    `[worker ${workerIndex + 1}/${workerCount}]`,
  );

  workerLog(`Starting with ${workerCount} workers`);

  const assigned = STATE_JOBS.filter(
    (_, index) => index % workerCount === workerIndex,
  );
  workerLog(`Assigned ${assigned.length} locations`);

  const results = [];
  for (const job of assigned) {
    results.push(await scrapeLocation(job, workerLog));
    await sleep(500);
  }

  const failures = results.filter((result) => !result.ok);
  workerLog(`Completed with ${failures.length} failures`);
  if (failures.length > 0) {
    process.exitCode = 1;
  }
}

function spawnWorker(workerIndex, workerCount) {
  return new Promise((resolve, reject) => {
    const child = spawn(
      process.execPath,
      [
        SCRIPT_PATH,
        "--worker",
        `--worker-index=${workerIndex}`,
        `--worker-count=${workerCount}`,
        `--mode=${CONFIG.__MODE || DEFAULT_SCRAPE_MODE}`,
      ],
      {
        stdio: ["ignore", "pipe", "pipe"],
        env: process.env,
      },
    );

    child.stdout.on("data", (chunk) => {
      process.stdout.write(chunk.toString());
    });

    child.stderr.on("data", (chunk) => {
      process.stderr.write(chunk.toString());
    });

    child.on("error", reject);
    child.on("exit", (code) => {
      if (code === 0) {
        resolve();
      } else {
        reject(new Error(`Worker ${workerIndex + 1} exited with code ${code}`));
      }
    });
  });
}

async function runCoordinator() {
  ensureDirectory(LOG_DIR);
  ensureDirectory(DATA_DIR);

  const coordinatorLogFile = path.join(
    LOG_DIR,
    "system",
    `coordinator_${RUN_STAMP}.log`,
  );
  const coordinatorLog = createStateLogger(coordinatorLogFile, "[coordinator]");

  coordinatorLog(
    `Starting ${STATE_JOBS.length} locations across ${WORKER_COUNT} workers`,
  );
  const workerBuckets = splitJobsRoundRobin(STATE_JOBS, WORKER_COUNT);
  workerBuckets.forEach((bucket, index) => {
    const names = bucket.map((job) => job.name).join(", ");
    coordinatorLog(`Worker ${index + 1}: ${names || "no assignments"}`);
  });

  const workerPromises = Array.from({ length: WORKER_COUNT }, (_, index) =>
    spawnWorker(index, WORKER_COUNT),
  );
  const settled = await Promise.allSettled(workerPromises);
  const failed = settled.filter((result) => result.status === "rejected");

  if (failed.length > 0) {
    coordinatorLog(`${failed.length} worker process(es) failed`);
    process.exitCode = 1;
  } else {
    coordinatorLog("All workers completed successfully");
  }
}

const args = parseArgs(process.argv.slice(2));
const mode = parseModeFromArgs(process.argv);
CONFIG = SCRAPE_MODE_CONFIGS[mode];
CONFIG.__MODE = mode;

if (args.worker) {
  await runWorker(args.workerIndex, args.workerCount);
} else {
  await runCoordinator();
}
