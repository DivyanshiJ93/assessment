const fs = require("fs");
const path = require("path");

const OUTPUT_DIR = path.join(__dirname, "output");
const MAX_DEPTH = 30;
const NAV_TIMEOUT_MS = 60000;
const STEP_TIMEOUT_MS = 12000;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function normalizeText(value) {
  return (value || "").replace(/\s+/g, " ").trim();
}

function questionKey(question) {
  return normalizeText((question || "").split("?")[0]).toLowerCase();
}

function parseEligibilityOutcome(text) {
  const normalized = normalizeText(text).toLowerCase();
  if (normalized.includes("may not be eligible")) {
    return "may not be eligible";
  }
  if (normalized.includes("may be eligible")) {
    return "may be eligible";
  }
  return null;
}

function ensureOutputDir(dirPath = OUTPUT_DIR) {
  if (!fs.existsSync(dirPath)) {
    fs.mkdirSync(dirPath, { recursive: true });
  }
}

function dedupeGroups(groups) {
  const seen = new Set();
  const unique = [];

  for (const group of groups || []) {
    const optionSig = (group.options || [])
      .map((opt) => `${normalizeText(opt.label)}::${opt.value || ""}`)
      .join("|");
    const signature = `${normalizeText(group.question)}::${group.fieldName || ""}::${optionSig}`;

    if (seen.has(signature)) {
      continue;
    }

    seen.add(signature);
    unique.push(group);
  }

  return unique;
}

async function loadPuppeteer() {
  // Dynamic import avoids a Node CJS/ESM edge case from puppeteer -> yargs on some environments.
  const mod = await import("puppeteer");
  return mod.default || mod;
}

async function getFormContext(page) {
  await page.waitForSelector("body", { timeout: NAV_TIMEOUT_MS });
  await sleep(1200);

  const frames = page.frames();
  for (const frame of frames) {
    try {
      if (frame === page.mainFrame()) {
        continue;
      }

      const hasFormSignals = await frame.evaluate(() => {
        return Boolean(
          document.querySelector(".form-group") ||
          document.querySelector('input[type="radio"]') ||
          document.querySelector('input[type="checkbox"]') ||
          document.querySelector("label[for]"),
        );
      });

      if (hasFormSignals) {
        return frame;
      }
    } catch (_error) {
      // Ignore inaccessible frame and continue searching.
    }
  }

  return page.mainFrame();
}

async function extractAllGroups(ctx) {
  return await ctx.evaluate(() => {
    const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();
    const isVisible = (element) => {
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return (
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        rect.width > 0 &&
        rect.height > 0
      );
    };

    const allGroups = Array.from(
      document.querySelectorAll(".form-group"),
    ).filter(isVisible);

    const leafGroups = allGroups.filter((group) => {
      const hasOwnOptions = group.querySelectorAll("label[for]").length > 0;
      if (!hasOwnOptions) {
        return false;
      }

      const childQuestionGroups = Array.from(
        group.querySelectorAll(".form-group"),
      ).filter(
        (child) =>
          child !== group && child.querySelectorAll("label[for]").length > 0,
      );

      return childQuestionGroups.length === 0;
    });

    return leafGroups
      .map((group) => {
        const labels = Array.from(group.querySelectorAll("label")).map(
          (label) => {
            const forAttr = label.getAttribute("for") || "";
            const input = forAttr ? document.getElementById(forAttr) : null;
            return {
              label: normalize(label.textContent),
              inputId: forAttr || null,
              value: input ? (input.value ?? null) : null,
              type: input ? (input.type ?? null) : null,
            };
          },
        );

        const questionNode =
          group.querySelector("div > div") ||
          group.querySelector("legend") ||
          group.querySelector("h1, h2, h3, h4, h5, h6") ||
          group.querySelector("p, span");

        const question = normalize(
          questionNode ? questionNode.textContent : group.textContent,
        );
        const fieldName =
          labels
            .find((opt) => opt.inputId)
            ?.inputId?.replace(/^\d+_root_/, "") || null;

        return {
          question,
          fieldName,
          options: labels,
        };
      })
      .filter((group) => group.question.length > 0);
  });
}

async function getCurrentStep(ctx) {
  return await ctx.evaluate(() => {
    const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();
    const isVisible = (element) => {
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return (
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        rect.width > 0 &&
        rect.height > 0
      );
    };

    const allGroups = Array.from(
      document.querySelectorAll(".form-group"),
    ).filter(isVisible);

    const leafGroups = allGroups.filter((group) => {
      const hasOwnOptions = group.querySelectorAll("label[for]").length > 0;
      if (!hasOwnOptions) {
        return false;
      }

      const childQuestionGroups = Array.from(
        group.querySelectorAll(".form-group"),
      ).filter(
        (child) =>
          child !== group && child.querySelectorAll("label[for]").length > 0,
      );

      return childQuestionGroups.length === 0;
    });

    const activeGroup = leafGroups[leafGroups.length - 1] || null;

    const terminalSelectors = [
      ".alert",
      ".result",
      '[class*="eligible"]',
      '[class*="result"]',
      '[class*="outcome"]',
    ];

    const terminalText = terminalSelectors
      .flatMap((selector) => Array.from(document.querySelectorAll(selector)))
      .map((el) => normalize(el.textContent))
      .filter(Boolean)
      .join(" | ");

    if (!activeGroup) {
      return {
        question: null,
        fieldName: null,
        options: [],
        signature: terminalText || "no-form-group",
        isTerminal: Boolean(terminalText),
        terminalText: terminalText || null,
      };
    }

    const questionNode =
      activeGroup.querySelector("div > div") ||
      activeGroup.querySelector("legend") ||
      activeGroup.querySelector("h1, h2, h3, h4, h5, h6") ||
      activeGroup.querySelector("p, span");

    const question = normalize(
      questionNode ? questionNode.textContent : activeGroup.textContent,
    );
    const options = Array.from(activeGroup.querySelectorAll("label"))
      .map((label) => {
        const inputId = label.getAttribute("for") || null;
        const input = inputId ? document.getElementById(inputId) : null;
        return {
          label: normalize(label.textContent),
          inputId,
          value: input ? (input.value ?? null) : null,
          type: input ? (input.type ?? null) : null,
        };
      })
      .filter((option) => option.label.length > 0);

    const fieldName =
      options.find((opt) => opt.inputId)?.inputId?.replace(/^\d+_root_/, "") ||
      null;
    const optionSignature = options
      .map((opt) => `${opt.label}:${opt.value || ""}`)
      .join("|");
    const signature = `${question}|${optionSignature}|${terminalText}`;
    const lowerQuestion = (question || "").toLowerCase();
    const isTerminal =
      options.length === 0 ||
      lowerQuestion.includes("result for scheme") ||
      lowerQuestion.includes("you are eligible") ||
      lowerQuestion.includes("you are not eligible") ||
      Boolean(terminalText);

    return {
      question,
      fieldName,
      options,
      signature,
      isTerminal,
      terminalText: terminalText || null,
    };
  });
}

async function clickOption(ctx, option) {
  return await ctx.evaluate((opt) => {
    const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();

    const clickByElement = (element) => {
      if (!element) {
        return false;
      }
      element.scrollIntoView({
        behavior: "instant",
        block: "center",
        inline: "center",
      });
      element.click();
      return true;
    };

    if (opt.inputId) {
      const input = document.getElementById(opt.inputId);
      if (clickByElement(input)) {
        return true;
      }

      const labelByFor = document.querySelector(
        `label[for="${CSS.escape(opt.inputId)}"]`,
      );
      if (clickByElement(labelByFor)) {
        return true;
      }
    }

    const labels = Array.from(document.querySelectorAll(".form-group label"));
    const target = labels.find(
      (label) => normalize(label.textContent) === normalize(opt.label),
    );
    if (clickByElement(target)) {
      return true;
    }

    return false;
  }, option);
}

async function waitForStepChange(ctx, previousSignature) {
  const start = Date.now();
  while (Date.now() - start < STEP_TIMEOUT_MS) {
    await sleep(300);
    const step = await getCurrentStep(ctx);
    if (step.signature !== previousSignature || step.isTerminal) {
      return true;
    }
  }

  return false;
}

async function clickSubmitIfPresent(ctx) {
  return await ctx.evaluate(() => {
    const normalize = (value) =>
      (value || "").replace(/\s+/g, " ").trim().toLowerCase();
    const isVisible = (element) => {
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return (
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        rect.width > 0 &&
        rect.height > 0
      );
    };

    const buttons = Array.from(
      document.querySelectorAll(
        'button[type="submit"], input[type="submit"], button',
      ),
    ).filter(isVisible);

    const submitBtn = buttons.find((button) => {
      const text = normalize(button.textContent || button.value || "");
      const type = normalize(button.getAttribute("type") || "");
      return type === "submit" || text === "submit" || text.includes("submit");
    });

    if (!submitBtn) {
      return false;
    }

    submitBtn.scrollIntoView({
      behavior: "instant",
      block: "center",
      inline: "center",
    });
    submitBtn.click();
    return true;
  });
}

async function getModalResult(ctx) {
  return await ctx.evaluate(() => {
    const normalize = (value) => (value || "").replace(/\s+/g, " ").trim();
    const isVisible = (element) => {
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return (
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        rect.width > 0 &&
        rect.height > 0
      );
    };

    const modal = Array.from(
      document.querySelectorAll(".modal-content, .modal, [role='dialog']"),
    ).find(isVisible);

    if (!modal) {
      return null;
    }

    const bodyText = normalize(modal.textContent || "");
    const strongText = Array.from(modal.querySelectorAll("strong"))
      .map((el) => normalize(el.textContent))
      .find(Boolean);

    return {
      text: bodyText || null,
      highlight: strongText || null,
    };
  });
}

async function clickModalOkayIfPresent(ctx) {
  return await ctx.evaluate(() => {
    const normalize = (value) =>
      (value || "").replace(/\s+/g, " ").trim().toLowerCase();
    const isVisible = (element) => {
      const style = window.getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return (
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        rect.width > 0 &&
        rect.height > 0
      );
    };

    const okayButton = Array.from(
      document.querySelectorAll(
        ".modal button, [role='dialog'] button, button",
      ),
    )
      .filter(isVisible)
      .find((button) => {
        const text = normalize(button.textContent || button.value || "");
        return text === "okay" || text === "ok";
      });

    if (!okayButton) {
      return false;
    }

    okayButton.scrollIntoView({
      behavior: "instant",
      block: "center",
      inline: "center",
    });
    okayButton.click();
    return true;
  });
}

async function submitAndCaptureEligibilityResult(ctx) {
  const submitted = await clickSubmitIfPresent(ctx);
  if (!submitted) {
    return null;
  }

  let modalResult = null;
  const start = Date.now();
  while (Date.now() - start < STEP_TIMEOUT_MS) {
    await sleep(300);
    modalResult = await getModalResult(ctx);
    if (modalResult) {
      break;
    }
  }

  if (!modalResult) {
    return {
      submitted: true,
      finalResult: null,
      modalText: null,
      clickedOkay: false,
    };
  }

  const resolvedText = modalResult.highlight || modalResult.text || "";
  const finalResult = parseEligibilityOutcome(resolvedText);
  const clickedOkay = await clickModalOkayIfPresent(ctx);

  return {
    submitted: true,
    finalResult,
    modalText: modalResult.text,
    highlightedText: modalResult.highlight,
    clickedOkay,
  };
}

async function resetToRoot(page, rulesUrl) {
  await page.goto(rulesUrl, {
    waitUntil: "networkidle2",
    timeout: NAV_TIMEOUT_MS,
  });
  await sleep(1200);
  return await getFormContext(page);
}

async function applyPathLinear(ctx, pathChoices, allQuestions) {
  // For linear forms: match each answer to its question group by fieldName, not by position
  for (const choice of pathChoices) {
    // Find the question group that matches this choice's fieldName
    const targetQuestion = allQuestions.find(
      (q) => q.fieldName === choice.fieldName,
    );

    if (!targetQuestion) {
      throw new Error(
        `Could not find question with fieldName: ${choice.fieldName}`,
      );
    }

    // Find the option in that question group
    const targetOption = targetQuestion.options.find(
      (opt) => opt.label === choice.label && opt.value === choice.value,
    );

    if (!targetOption) {
      throw new Error(
        `Could not find option "${choice.label}" in question "${targetQuestion.question}"`,
      );
    }

    // Click the option
    const clicked = await clickOption(ctx, targetOption);
    if (!clicked) {
      throw new Error(
        `Failed to click option "${choice.label}" for question "${targetQuestion.question}"`,
      );
    }

    // Small delay to let form process
    await sleep(300);
  }
}

async function applyPath(ctx, pathChoices) {
  for (const choice of pathChoices) {
    const currentStep = await getCurrentStep(ctx);
    if (!currentStep || currentStep.isTerminal) {
      break;
    }

    const option = currentStep.options.find((opt) => {
      if (choice.inputId && opt.inputId === choice.inputId) {
        return true;
      }
      if (
        choice.value != null &&
        opt.value === choice.value &&
        choice.label === opt.label
      ) {
        return true;
      }
      return choice.label === opt.label;
    });

    if (!option) {
      throw new Error(`Could not replay path option: ${choice.label}`);
    }

    const clicked = await clickOption(ctx, option);
    if (!clicked) {
      throw new Error(
        `Failed to click option during path replay: ${choice.label}`,
      );
    }

    await waitForStepChange(ctx, currentStep.signature);
  }
}

async function buildDecisionTree(
  page,
  rulesUrl,
  pathChoices = [],
  seenQuestionKeys = new Set(),
  depth = 0,
) {
  if (depth > MAX_DEPTH) {
    return {
      truncated: true,
      reason: `Max depth ${MAX_DEPTH} reached`,
    };
  }

  const ctx = await resetToRoot(page, rulesUrl);
  await applyPath(ctx, pathChoices);

  const step = await getCurrentStep(ctx);
  if (!step || !step.question) {
    const submitResult = await submitAndCaptureEligibilityResult(ctx);
    return {
      terminal: true,
      result:
        submitResult?.finalResult ||
        parseEligibilityOutcome(submitResult?.modalText || "") ||
        step?.terminalText ||
        "No active question detected",
      submission: submitResult || null,
    };
  }

  if (step.isTerminal || step.options.length === 0) {
    const submitResult = await submitAndCaptureEligibilityResult(ctx);
    return {
      terminal: true,
      result:
        submitResult?.finalResult ||
        parseEligibilityOutcome(submitResult?.modalText || "") ||
        step.terminalText ||
        step.question,
      question: step.question,
      submission: submitResult || null,
    };
  }

  const qKey = questionKey(step.question);
  if (seenQuestionKeys.has(qKey)) {
    const submitResult = await submitAndCaptureEligibilityResult(ctx);
    if (submitResult?.submitted) {
      return {
        terminal: true,
        question: step.question,
        result:
          submitResult.finalResult ||
          parseEligibilityOutcome(submitResult.modalText || "") ||
          step.terminalText ||
          step.question,
        submission: submitResult,
        loopDetected: true,
      };
    }

    return {
      loopDetected: true,
      question: step.question,
      submission: null,
    };
  }

  const updatedSeen = new Set(seenQuestionKeys);
  updatedSeen.add(qKey);

  const node = {
    question: step.question,
    fieldName: step.fieldName,
    options: [],
  };

  for (const option of step.options) {
    const nextPath = [
      ...pathChoices,
      {
        label: option.label,
        value: option.value,
        inputId: option.inputId,
      },
    ];

    try {
      const child = await buildDecisionTree(
        page,
        rulesUrl,
        nextPath,
        updatedSeen,
        depth + 1,
      );
      node.options.push({
        label: option.label,
        value: option.value,
        inputId: option.inputId,
        next: child,
      });
    } catch (error) {
      node.options.push({
        label: option.label,
        value: option.value,
        inputId: option.inputId,
        next: null,
        error: error.message,
      });
    }
  }

  return node;
}

async function buildLinearCombinations(page, rulesUrl, allQuestions) {
  // Generate all possible combinations of answers for linear form
  function generateCombinations(questions) {
    if (questions.length === 0) {
      return [[]];
    }

    const [firstQ, ...rest] = questions;
    const restCombinations = generateCombinations(rest);
    const combinations = [];

    for (const option of firstQ.options) {
      for (const restCombo of restCombinations) {
        combinations.push([
          {
            question: firstQ.question,
            label: option.label,
            value: option.value,
            inputId: option.inputId,
            fieldName: firstQ.fieldName,
          },
          ...restCombo,
        ]);
      }
    }

    return combinations;
  }

  const allCombinations = generateCombinations(allQuestions);
  const results = [];

  console.log(
    `\n[Linear Form] Testing ${allCombinations.length} combinations of all questions...\n`,
  );

  for (let i = 0; i < allCombinations.length; i++) {
    const combination = allCombinations[i];
    const combinationNum = i + 1;

    // Log the combination being tested
    const answers = combination.map((choice) => `${choice.label}`).join(" → ");
    console.log(
      `[Combination ${combinationNum}/${allCombinations.length}] ${answers}`,
    );

    try {
      // Reset and apply all answers for this combination
      const ctx = await resetToRoot(page, rulesUrl);
      await applyPathLinear(ctx, combination, allQuestions);

      // Submit and capture result
      const submitResult = await submitAndCaptureEligibilityResult(ctx);

      const result = {
        combinationIndex: combinationNum,
        selectedAnswers: combination.map((choice) => ({
          question: choice.question,
          label: choice.label,
        })),
        result:
          submitResult?.finalResult ||
          parseEligibilityOutcome(submitResult?.modalText || "") ||
          null,
        submitted: Boolean(submitResult?.submitted),
        modalText: submitResult?.modalText || null,
        highlightedText: submitResult?.highlightedText || null,
      };

      results.push(result);

      // Log result
      console.log(`  → Result: ${result.result || "No eligibility info"}\n`);
    } catch (error) {
      const result = {
        combinationIndex: combinationNum,
        selectedAnswers: combination.map((choice) => ({
          question: choice.question,
          label: choice.label,
        })),
        error: error.message,
        result: null,
        submitted: false,
      };

      results.push(result);
      console.log(`  → Error: ${error.message}\n`);
    }
  }

  console.log(
    `[Linear Form] Completed testing ${allCombinations.length} combinations.\n`,
  );

  return results;
}

async function scrapeSlug(page, slug) {
  const rulesUrl = `https://rules.myscheme.gov.in/check-eligibility/${slug}?source=myscheme&theme=light`;
  const schemeUrl = `https://www.myscheme.gov.in/schemes/${slug}`;

  await page.goto(rulesUrl, {
    waitUntil: "networkidle2",
    timeout: NAV_TIMEOUT_MS,
  });
  await sleep(1500);

  const ctx = await getFormContext(page);
  const groups = dedupeGroups(await extractAllGroups(ctx));
  const initialStep = await getCurrentStep(ctx);

  const uniqueFieldNames = new Set(
    groups.map((group) => group.fieldName).filter(Boolean),
  );
  const isLikelyLinearForm = groups.length > 1 && uniqueFieldNames.size > 1;

  const payload = {
    slug,
    schemeUrl,
    eligibilityUrl: rulesUrl,
    scrapedAt: new Date().toISOString(),
    formType: isLikelyLinearForm ? "linear" : "decision-tree",
  };

  if (!initialStep || (!initialStep.question && !initialStep.terminalText)) {
    payload.formType = "none";
    payload.note = "No form or result block detected on eligibility page";
    return payload;
  }

  if (isLikelyLinearForm) {
    payload.questions = groups.map((group) => ({
      question: group.question,
      fieldName: group.fieldName,
      options: group.options.map((option) => ({
        label: option.label,
        value: option.value,
        inputId: option.inputId,
      })),
    }));
    payload.note = "Linear form - feature skipped for now";
    return payload;
  }

  payload.decisionTree = await buildDecisionTree(page, rulesUrl);
  return payload;
}

module.exports = {
  OUTPUT_DIR,
  NAV_TIMEOUT_MS,
  ensureOutputDir,
  loadPuppeteer,
  scrapeSlug,
};
