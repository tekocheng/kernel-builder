/**
 * Telegram webhook message command router and inline callback dispatcher.
 */

import {
  cancelWorkflowRun,
  dispatchWorkflow,
  escapeHtml,
  fetchGitHubPublicFallback,
  ghFetch,
  isAllowedUser,
  isProtectedInternalTag,
  repoFromEnv,
  sanitizeError,
  tgApi,
  utf8ByteLen,
} from "./core.js";
import {
  OPS_ACTIONS,
  findStaleDuplicateRuns,
  getOpsAction,
  isValidRollbackTag,
  renderCheckCommandMessage,
  renderHealthMessage,
  renderLogsMessage,
  renderOpsConfirm,
  renderOpsMenu,
  renderQueueMessage,
  renderRollbackConfirm,
  renderRollbackMessage,
  renderStatsMessage,
  renderStatusMessage,
} from "./ops_health.js";
import {
  applyReleaseVerification,
  findReleaseByTagOrId,
  parseVerifiedStamp,
  parseVerifyCommand,
  renderCompatMessage,
  renderDiffMessage,
  renderDraftsMessage,
  renderLatestMessage,
  renderReleaseRebuildConfirm,
  renderReleasesMessage,
} from "./releases_diff.js";
import {
  VALID_NEWS_FEED_RE,
  extractAnnounceFromPreviewMessage,
  extractYankFromPreviewMessage,
  parseAnnounceCommand,
  parseEditCaptionCommand,
  parseNewsCommand,
  parsePinIndexCommand,
  parsePromoteCommand,
  parseYankCommand,
  renderAnnounceConfirm,
  renderChannelMessage,
  renderNewsMessage,
  renderYankConfirm,
} from "./channel_news.js";
import {
  renderChangelogMessage,
  renderChangelogPicker,
} from "./changelog.js";

export function createHandlers(deps) {
  const {
    LKM_BRANCHES,
    LKM_VARIANTS,
    BUILD_PRESETS,
    PREFLIGHT_ALLOWED_SOURCES,
    getBuildPreset,
    renderPresetsMenu,
    renderPresetConfirm,
    encodeState,
    decodeState,
    applyStateAction,
    buildWorkflowPayload,
    renderRootMenu,
    renderMenu,
    parseQuickCommand,
    parseLkmCommand,
    parseRebuildCommand,
    parseDryRunCommand,
    parsePreflightCommand,
    parseTestSusfsCommand,
    parseMatrixCommand,
    helpText,
  } = deps;

  async function handleMessage(msg, env) {
    const fromId = msg.from && msg.from.id;
    if (!isAllowedUser(fromId, env)) return;

    const text = String(msg.text || "").trim();
    if (!text.startsWith("/")) return;

    const chatId = msg.chat.id;
    const threadId = msg.message_thread_id;
    const replyBase = {
      chat_id: chatId,
      disable_web_page_preview: true,
      ...(threadId ? { message_thread_id: threadId } : {}),
    };

    const match = text.match(/^\/([a-zA-Z0-9_]+)(?:@[a-zA-Z0-9_]+)?(?:\s+([\s\S]*))?$/);
    if (!match) return;
    const cmd = match[1].toLowerCase();
    const rest = (match[2] || "").trim();

    try {
      if (cmd === "start" || cmd === "help") {
        const root = renderRootMenu();
        await tgApi(env, "sendMessage", { ...replyBase, text: helpText(), reply_markup: root.reply_markup });
        return;
      }

      if (cmd === "build" || cmd === "menu") {
        const root = renderRootMenu();
        await tgApi(env, "sendMessage", { ...replyBase, text: root.text, reply_markup: root.reply_markup });
        return;
      }

      if (cmd === "presets" || cmd === "preset") {
        if (rest) {
          const confirmView = renderPresetConfirm(rest);
          if (!confirmView) {
            const ids = BUILD_PRESETS.map((p) => p.id).join(", ");
            await tgApi(env, "sendMessage", { ...replyBase, text: `Unknown preset '${rest}'. Available: ${ids}` });
            return;
          }
          await tgApi(env, "sendMessage", { ...replyBase, text: confirmView.text, reply_markup: confirmView.reply_markup });
          return;
        }
        const view = renderPresetsMenu();
        await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
        return;
      }

      if (cmd === "ops") {
        if (rest) {
          const confirmView = renderOpsConfirm(rest);
          if (!confirmView) {
            const ids = OPS_ACTIONS.map((op) => op.id).join(", ");
            await tgApi(env, "sendMessage", { ...replyBase, text: `Unknown operation '${rest}'. Available: ${ids}` });
            return;
          }
          await tgApi(env, "sendMessage", { ...replyBase, text: confirmView.text, reply_markup: confirmView.reply_markup });
          return;
        }
        const view = renderOpsMenu();
        await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
        return;
      }

      if (cmd === "health") {
        const view = await renderHealthMessage(env);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "stats") {
        const view = await renderStatsMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "check") {
        const view = renderCheckCommandMessage();
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          parse_mode: view.parse_mode,
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "verify" || cmd === "verified") {
        const parsed = parseVerifyCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const res = await applyReleaseVerification(env, parsed);
        if (!res.ok) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Verification failed: ${res.error}` });
          return;
        }
        const rel = res.rel;
        const relTag = String(rel.tag_name || parsed.tag).trim();
        const lines = res.clear
          ? [`<b>Cleared Device Verification</b> — <code>${escapeHtml(relTag)}</code>`]
          : [
              `<b>Device Verification Saved</b> — <code>${escapeHtml(relTag)}</code>`,
              `Device: <code>${escapeHtml(res.stamp.device)}</code> | Date: <code>${escapeHtml(res.stamp.date)}</code>`,
              ...(res.stamp.note ? [`Summary: ${escapeHtml(res.stamp.note)}`] : []),
              ...(res.kmiError ? ["Warning: dmesg_kmi=ERROR detected in pasted report. Review before promoting."] : []),
            ];
        const kb = [];
        const row1 = [];
        if (rel.draft || rel.prerelease) {
          const promCb = `promote:ask:${relTag}`;
          if (utf8ByteLen(promCb) <= 64) {
            row1.push({ text: "Promote to Public", callback_data: promCb });
          }
          row1.push({ text: "Drafts", callback_data: "draft:list" });
        } else {
          const syncCb = `chan:sync:${relTag}`;
          if (utf8ByteLen(syncCb) <= 64) {
            row1.push({ text: "Sync Channel Caption", callback_data: syncCb });
          }
        }
        if (row1.length > 0) kb.push(row1);
        if (rel.html_url) {
          kb.push([{ text: "Open Release", url: rel.html_url }]);
        }
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: lines.join("\n"),
          parse_mode: "HTML",
          ...(kb.length ? { reply_markup: { inline_keyboard: kb } } : {}),
        });
        return;
      }

      if (cmd === "drafts" || cmd === "draft") {
        const view = await renderDraftsMessage(env);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "changelog" || cmd === "cl") {
        const view = await renderChangelogMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "compat") {
        const view = await renderCompatMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "promote") {
        const parsed = parsePromoteCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Promotion started: ${parsed.label}\nWorkflow: promote-release.yml`
            : `Failed to dispatch promote-release.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "channel" || cmd === "chan") {
        const view = await renderChannelMessage(env, rest.trim());
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "editcaption" || cmd === "caption") {
        const parsed = parseEditCaptionCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Channel update started: ${parsed.label}\nWorkflow: channel-manager.yml`
            : `Failed to dispatch channel-manager.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "pinindex" || cmd === "index") {
        const parsed = parsePinIndexCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Channel index job started: ${parsed.label}\nWorkflow: channel-manager.yml`
            : `Failed to dispatch channel-manager.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "news") {
        const parsed = parseNewsCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        if (parsed.mode === "view") {
          const view = await renderNewsMessage(env, parsed.feedId);
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
          });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `News feed job started: ${parsed.label}\nWorkflow: news-feed.yml`
            : `Failed to dispatch news-feed.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "announce") {
        const parsed = parseAnnounceCommand(rest, repoFromEnv(env));
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const confirmView = renderAnnounceConfirm(parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: confirmView.text,
          parse_mode: confirmView.parse_mode,
          reply_markup: confirmView.reply_markup,
        });
        return;
      }

      if (cmd === "yank") {
        const parsed = parseYankCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const confirmView = renderYankConfirm(parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: confirmView.text,
          parse_mode: confirmView.parse_mode,
          reply_markup: confirmView.reply_markup,
        });
        return;
      }

      if (cmd === "logs" || cmd === "log") {
        const view = await renderLogsMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "status") {
        const view = await renderStatusMessage(env);
        await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
        return;
      }

      if (cmd === "latest") {
        const view = await renderLatestMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "releases" || cmd === "rel") {
        const view = await renderReleasesMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "diff") {
        const view = await renderDiffMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }

      if (cmd === "id" || cmd === "whoami") {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Telegram User ID: <code>${escapeHtml(fromId)}</code>\nChat ID: <code>${escapeHtml(chatId)}</code>\n\nSet this User ID in GitHub Secret/Variable <code>TELEGRAM_ADMIN_CHAT_ID</code> for private build notifications.`,
          parse_mode: "HTML",
        });
        return;
      }

      if (cmd === "rebuild" || cmd === "reproduce") {
        const parsed = parseRebuildCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        if (dispatched.ok) {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Workflow started: ${parsed.label}\nWorkflow: reproduce.yml`,
            reply_markup: {
              inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
            },
          });
        } else {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Failed to dispatch reproduce.yml: ${dispatched.error}`,
          });
        }
        return;
      }

      if (cmd === "dryrun" || cmd === "dry_run") {
        const parsed = parseDryRunCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        if (dispatched.ok) {
          const tgNote = parsed.inputs.send_telegram === "true"
            ? "\nMatrix summary will be sent to Telegram upon completion (~2-3 min)."
            : "\nTelegram notification disabled (check GitHub Actions).";
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Dry-run started: ${parsed.label}${tgNote}`,
            reply_markup: {
              inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
            },
          });
        } else {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Failed to dispatch dry-run.yml: ${dispatched.error}`,
          });
        }
        return;
      }

      if (cmd === "preflight" || cmd === "pre_flight") {
        const parsed = parsePreflightCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid /preflight command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Pre-flight guard started: ${parsed.label}\n${parsed.inputs.notify_telegram === "true" ? "Report will be sent to Admin chat (~20s)." : "Telegram report disabled (check GitHub Actions)."}`
            : `Failed to dispatch preflight.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "testsusfs" || cmd === "test_susfs") {
        const parsed = parseTestSusfsCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Sandbox started: ${parsed.label}\nResult will be sent to Admin DM (~60s).`
            : `Failed to dispatch test-susfs.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "matrix") {
        const parsed = parseMatrixCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: dispatched.ok
            ? `Matrix started: ${parsed.label}\nSummary will be sent to Admin DM (~2 min).`
            : `Failed to dispatch compat-matrix.yml: ${dispatched.error}`,
          ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
        });
        return;
      }

      if (cmd === "queue" || cmd === "q") {
        const view = await renderQueueMessage(env);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "rollback" || cmd === "rb") {
        const view = await renderRollbackMessage(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        return;
      }

      if (cmd === "cancel") {
        if (!/^\d+$/.test(rest)) {
          await tgApi(env, "sendMessage", { ...replyBase, text: "Format: /cancel <run_id> (or use /status and tap Cancel)." });
          return;
        }
        const res = await cancelWorkflowRun(env, rest);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: res.ok ? `Cancel requested for run #${rest}.` : `Failed to cancel run #${rest} (${res.error}).`,
        });
        return;
      }

      if (cmd === "lkm") {
        const parsed = parseLkmCommand(rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        if (dispatched.ok) {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Workflow started: ${parsed.label}\nWorkflow: ${parsed.workflow}`,
            reply_markup: {
              inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
            },
          });
        } else {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Failed to dispatch ${parsed.workflow}: ${dispatched.error}`,
          });
        }
        return;
      }

      if (cmd === "aospa" || cmd === "aosp" || cmd === "melt" || cmd === "bouquet") {
        const parsed = parseQuickCommand(cmd, rest);
        if (!parsed || parsed.error) {
          await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        if (dispatched.ok) {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Workflow started: ${parsed.label}\nWorkflow: ${parsed.workflow}`,
            reply_markup: {
              inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
            },
          });
        } else {
          await tgApi(env, "sendMessage", {
            ...replyBase,
            text: `Failed to dispatch ${parsed.workflow}: ${dispatched.error}`,
          });
        }
      }
    } catch (err) {
      await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${sanitizeError(err, env)}` });
    }
  }

  async function handleCallback(cb, env) {
    const fromId = cb.from && cb.from.id;
    if (!isAllowedUser(fromId, env)) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unauthorized", show_alert: false });
      return;
    }

    const data = String(cb.data || "");
    const msg = cb.message;
    if (!msg || !msg.chat) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    const editBase = {
      chat_id: msg.chat.id,
      message_id: msg.message_id,
      disable_web_page_preview: true,
    };

    try {
      if (data === "menu:root") {
        const root = renderRootMenu();
        await tgApi(env, "editMessageText", { ...editBase, text: root.text, reply_markup: root.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("chan:")) {
        if (data === "chan:view") {
          const view = await renderChannelMessage(env);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (data.startsWith("chan:tag:")) {
          const tag = data.slice("chan:tag:".length).trim();
          if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
            return;
          }
          const view = await renderChannelMessage(env, tag);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (data === "chan:act:refresh-index" || data === "chan:act:repin-index") {
          const action = data.endsWith("repin-index") ? "repin-index" : "refresh-index";
          const dispatched = await dispatchWorkflow(env, {
            workflow: "channel-manager.yml",
            label: action === "repin-index" ? "Re-Pin Channel Index" : "Refresh Channel Index",
            inputs: { action, tag: "", note: "", clear_note: "false", slot: "", dry_run: "false" },
          });
          if (dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Dispatched ${action}...`,
            });
            await tgApi(env, "sendMessage", {
              chat_id: msg.chat.id,
              ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
              text: `Channel index job started (${action}).\nWorkflow: channel-manager.yml`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }

        if (data.startsWith("chan:sync:") || data.startsWith("chan:clr:")) {
          const clearNote = data.startsWith("chan:clr:");
          const tag = data.slice(clearNote ? "chan:clr:".length : "chan:sync:".length).trim();
          if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
            return;
          }
          const action = clearNote ? "edit-caption" : "sync-caption";
          const dispatched = await dispatchWorkflow(env, {
            workflow: "channel-manager.yml",
            label: `${clearNote ? "Clear Caption Note" : "Sync Caption"} (${tag})`,
            inputs: {
              action,
              tag,
              note: "",
              clear_note: clearNote ? "true" : "false",
              slot: "",
              dry_run: "false",
            },
          });
          if (dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Dispatched ${action} for ${tag}...`,
            });
            await tgApi(env, "sendMessage", {
              chat_id: msg.chat.id,
              ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
              text: `Channel caption job started for ${tag} (${action}).\nWorkflow: channel-manager.yml`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }

        if (data.startsWith("chan:rmask:")) {
          const tag = data.slice("chan:rmask:".length).trim();
          if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
            return;
          }
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `<b>Confirm Remove Slot</b>\n\nRemove <code>${escapeHtml(tag)}</code> from the live pinned Latest Releases Index?\n(This does not delete the ZIP message in the channel.)`,
            parse_mode: "HTML",
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Confirm Remove", callback_data: `chan:rmgo:${tag}` },
                  { text: "Cancel", callback_data: `chan:tag:${tag}` },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (data.startsWith("chan:rmgo:")) {
          const tag = data.slice("chan:rmgo:".length).trim();
          if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
            return;
          }
          const dispatched = await dispatchWorkflow(env, {
            workflow: "channel-manager.yml",
            label: `Remove Channel Index Slot (${tag})`,
            inputs: {
              action: "remove-slot",
              tag: "",
              note: "",
              clear_note: "false",
              slot: tag,
              dry_run: "false",
            },
          });
          if (dispatched.ok) {
            await tgApi(env, "editMessageText", {
              ...editBase,
              text: `Remove slot job started for <code>${escapeHtml(tag)}</code>.\nWorkflow: channel-manager.yml`,
              parse_mode: "HTML",
              reply_markup: {
                inline_keyboard: [
                  [{ text: "Open Actions", url: dispatched.actionsUrl }],
                  [{ text: "Back to Channel", callback_data: "chan:view" }],
                ],
              },
            });
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Removing ${tag} from index...` });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }
      }

      if (data.startsWith("news:")) {
        if (data === "news:view") {
          const view = await renderNewsMessage(env);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (data.startsWith("news:feed:")) {
          const fid = data.slice("news:feed:".length).trim().toLowerCase();
          if (!fid || !VALID_NEWS_FEED_RE.test(fid)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid feed id.", show_alert: true });
            return;
          }
          const view = await renderNewsMessage(env, fid);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (data === "news:dir" || data === "news:repin") {
          const action = data === "news:repin" ? "repin-directory" : "refresh-directory";
          const dispatched = await dispatchWorkflow(env, {
            workflow: "news-feed.yml",
            label: action === "repin-directory" ? "Re-Pin APK & Tools Directory" : "Refresh APK & Tools Directory",
            inputs: { action, feed_id: "", dry_run: "false", force_post: "false", seed_only: "false" },
          });
          if (dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Dispatched ${action}...` });
            await tgApi(env, "sendMessage", {
              chat_id: msg.chat.id,
              ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
              text: `News directory job started (${action}).\nWorkflow: news-feed.yml`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }

        const parts = data.split(":");
        const op = parts[1] || "";
        const fid = (parts[2] || "").trim().toLowerCase();
        if ((op === "run" || op === "dry" || op === "seed" || op === "force" || op === "mute" || op === "unmute") && (!fid || VALID_NEWS_FEED_RE.test(fid))) {
          if ((op === "force" || op === "mute" || op === "unmute") && !fid) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Missing feed id.", show_alert: true });
            return;
          }
          const wfAction = (op === "mute" || op === "unmute") ? op : "poll";
          const dispatched = await dispatchWorkflow(env, {
            workflow: "news-feed.yml",
            label: `News ${op}${fid ? ` (${fid})` : ""}`,
            inputs: {
              action: wfAction,
              feed_id: fid,
              dry_run: op === "dry" ? "true" : "false",
              force_post: op === "force" ? "true" : "false",
              seed_only: op === "seed" ? "true" : "false",
            },
          });
          if (dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Dispatched news ${op}${fid ? ` (${fid})` : ""}...`,
            });
            await tgApi(env, "sendMessage", {
              chat_id: msg.chat.id,
              ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
              text: `News feed job started (${op}${fid ? `: ${fid}` : ""}).\nWorkflow: news-feed.yml`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }
      }

      if (data.startsWith("ann:")) {
        if (data === "ann:cancel") {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: "Announcement cancelled.",
            reply_markup: { inline_keyboard: [] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled" });
          return;
        }
        const mAnn = data.match(/^ann:go:(channel|news):(0|1)$/);
        if (mAnn) {
          const target = mAnn[1];
          const silent = mAnn[2] === "1";
          const bodyText = extractAnnounceFromPreviewMessage(msg);
          if (!bodyText) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Could not read announcement body.", show_alert: true });
            return;
          }
          const rechecked = parseAnnounceCommand(`${target}${silent ? " --silent" : ""} ${bodyText}`, repoFromEnv(env));
          if (!rechecked || rechecked.error) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: rechecked ? rechecked.error : "Invalid announcement", show_alert: true });
            return;
          }
          const dispatched = await dispatchWorkflow(env, {
            workflow: "news-feed.yml",
            label: `Announcement (${target}${silent ? ", silent" : ""})`,
            inputs: {
              action: "announce",
              feed_id: "",
              dry_run: "false",
              force_post: "false",
              seed_only: "false",
              announce_target: target,
              announce_text: rechecked.text,
              announce_silent: silent ? "true" : "false",
            },
          });
          if (dispatched.ok) {
            await tgApi(env, "editMessageText", {
              ...editBase,
              text: `<b>Announcement dispatched</b>\nTarget: <code>${escapeHtml(target)}</code> (${silent ? "silent" : "normal"})\n\n<pre>${escapeHtml(rechecked.text)}</pre>`,
              parse_mode: "HTML",
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Announcement dispatched!" });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }
      }

      if (data.startsWith("yank:")) {
        if (data === "yank:cancel") {
          await tgApi(env, "editMessageText", { ...editBase, text: "Release yank cancelled." });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled" });
          return;
        }
        if (data.startsWith("yank:go:")) {
          const parts = data.split(":");
          const announceFlag = parts[2] === "1" ? "true" : "false";
          const dryFlag = parts[3] === "1" ? "true" : "false";
          const extracted = extractYankFromPreviewMessage(msg);
          if (!extracted.tag || !/^[A-Za-z0-9._-]+$/.test(extracted.tag) || isProtectedInternalTag(extracted.tag)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Could not read release tag.", show_alert: true });
            return;
          }
          const dispatched = await dispatchWorkflow(env, {
            workflow: "channel-manager.yml",
            label: `Yank ${extracted.tag}`,
            inputs: {
              action: "yank-release",
              tag: extracted.tag,
              note: extracted.reason,
              clear_note: "false",
              slot: "",
              announce_yank: announceFlag,
              dry_run: dryFlag,
            },
          });
          if (dispatched.ok) {
            await tgApi(env, "editMessageText", {
              ...editBase,
              text: `Release yank started for ${extracted.tag} (${dryFlag === "true" ? "dry-run" : "live"}).\nWorkflow: channel-manager.yml`,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Yanking ${extracted.tag}...` });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }
      }

      if (data.startsWith("promote:")) {
        const firstColon = data.indexOf(":");
        const secondColon = data.indexOf(":", firstColon + 1);
        const action = secondColon > firstColon ? data.slice(firstColon + 1, secondColon) : "";
        const tag = secondColon > firstColon ? data.slice(secondColon + 1).trim() : "";
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "Invalid or protected release tag.",
            show_alert: true,
          });
          return;
        }
        const existingRows = Array.isArray(msg.reply_markup?.inline_keyboard)
          ? msg.reply_markup.inline_keyboard.filter(
              (row) => Array.isArray(row) && !row.some((btn) => String(btn?.callback_data || "").startsWith("promote:")),
            )
          : [];
        const markupBase = { chat_id: msg.chat.id, message_id: msg.message_id };

        if (action === "ask") {
          await tgApi(env, "editMessageReplyMarkup", {
            ...markupBase,
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Confirm Promote", callback_data: `promote:go:${tag}` },
                  { text: "Cancel", callback_data: `promote:no:${tag}` },
                ],
                ...existingRows,
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Tap Confirm Promote to publish ${tag} to public channel.`,
          });
          return;
        }

        if (action === "no") {
          await tgApi(env, "editMessageReplyMarkup", {
            ...markupBase,
            reply_markup: {
              inline_keyboard: [
                [{ text: "Promote to Public", callback_data: `promote:ask:${tag}` }],
                ...existingRows,
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled." });
          return;
        }

        if (action === "go" || action === "run") {
          const dispatched = await dispatchWorkflow(env, {
            workflow: "promote-release.yml",
            label: `Promote Release ${tag}`,
            inputs: { tag, send_public: "true", dry_run: "false", force: "false" },
          });
          if (dispatched.ok) {
            await tgApi(env, "editMessageReplyMarkup", {
              ...markupBase,
              reply_markup: { inline_keyboard: existingRows },
            });
            await tgApi(env, "sendMessage", {
              chat_id: msg.chat.id,
              ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
              text: `Promotion started: Promote Release ${tag}\nWorkflow: promote-release.yml`,
              disable_web_page_preview: true,
              reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
            });
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Promoting ${tag}...` });
          } else {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed to dispatch promote: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
          }
          return;
        }
      }

      if (data.startsWith("compat:lkm:")) {
        const parts = data.split(":");
        const branch = String(parts[2] || "").trim().toLowerCase();
        const sha = String(parts[3] || "").trim();
        if (!LKM_BRANCHES.includes(branch) || (sha && !/^[0-9a-fA-F]{7,40}$/.test(sha))) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "Invalid LKM branch or commit SHA.",
            show_alert: true,
          });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "build-aospa-lkm.yml",
          label: `AOSPA LKM (${branch}${sha ? ` @ ${sha}` : ""})`,
          inputs: {
            source_branch: branch,
            ksu_variant: "KernelSU-Official",
            include_nomount: "true",
            ...(sha ? { kernel_ref: sha } : {}),
          },
        });
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: dispatched.ok
            ? `AOSPA LKM build started for ${branch} @ ${sha}\nWorkflow: build-aospa-lkm.yml`
            : `Failed to dispatch build-aospa-lkm.yml: ${dispatched.error}`,
          reply_markup: {
            inline_keyboard: [
              ...(dispatched.ok ? [[{ text: "Open Actions", url: dispatched.actionsUrl }]] : []),
              [{ text: "Menu", callback_data: "menu:root" }],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("fix:") || data.startsWith("lkm:go:")) {
        const stripAndNotify = async (prefix, text, actionsUrl, toastText) => {
          const remainingRows = Array.isArray(msg.reply_markup?.inline_keyboard)
            ? msg.reply_markup.inline_keyboard.filter(
                (row) => Array.isArray(row) && !row.some((btn) => String(btn?.callback_data || "").startsWith(prefix)),
              )
            : [];
          await tgApi(env, "editMessageReplyMarkup", {
            chat_id: msg.chat.id,
            message_id: msg.message_id,
            reply_markup: { inline_keyboard: remainingRows },
          });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: actionsUrl }]] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: toastText });
        };

        if (data.startsWith("fix:")) {
          const parts = data.split(":");
          const code = String(parts[1] || "").trim();
          const runId = String(parts[2] || "").trim();
          const fixSpecs = {
            thin: { label: "Retry with ThinLTO", overrides: { override_lto: "thin" } },
            sus_s: { label: "Retry with SUSFS=stable", overrides: { override_susfs: "stable" } },
            sus_0: { label: "Retry without SUSFS", overrides: { override_susfs: "none" } },
            nm_0: { label: "Retry without NoMount", overrides: { override_nomount: "none" } },
            same: { label: "Retry Failed Jobs", overrides: {} },
          };
          const spec = Object.prototype.hasOwnProperty.call(fixSpecs, code) ? fixSpecs[code] : null;
          if (!spec || !/^\d+$/.test(runId)) {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid recovery action or run ID.", show_alert: true });
            return;
          }
          const repo = repoFromEnv(env);
          let ok = false;
          let errMsg = "";
          let mode = "reproduce.yml";
          let actionsUrl = `https://github.com/${repo}/actions/runs/${encodeURIComponent(runId)}`;
          if (code === "same") {
            try {
              const rerunRes = await ghFetch(
                env,
                `/repos/${repo}/actions/runs/${encodeURIComponent(runId)}/rerun-failed-jobs`,
                { method: "POST" },
              );
              if (rerunRes.ok || rerunRes.status === 201) {
                ok = true;
                mode = "rerun-failed-jobs";
              }
            } catch {
              // Fall back to reproduce.yml below.
            }
          }
          if (!ok) {
            const dispatched = await dispatchWorkflow(env, {
              workflow: "reproduce.yml",
              label: `${spec.label} (#${runId})`,
              inputs: { run_id: runId, ...spec.overrides },
            });
            ok = dispatched.ok;
            errMsg = dispatched.error || "";
            if (dispatched.actionsUrl) actionsUrl = dispatched.actionsUrl;
          }
          if (ok) {
            await stripAndNotify("fix:", `Recovery started: ${spec.label} (run #${runId})\nMode: ${mode}`, actionsUrl, `${spec.label}...`);
          } else {
            await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Recovery failed: ${String(errMsg || "unknown").slice(0, 140)}`, show_alert: true });
          }
          return;
        }

        const parts = data.split(":");
        const branch = String(parts[2] || "").trim().toLowerCase();
        const triple = String(parts[3] || "").trim().toLowerCase();
        const validTriple = triple === "latest" || /^[0-9a-f]{7,12}-m[0-9a-f]{6,12}-d[0-9a-f]{6,12}$/.test(triple);
        if (!LKM_BRANCHES.includes(branch) || !validTriple) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid AOSPA LKM branch or triple.", show_alert: true });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "build-aospa-lkm.yml",
          label: `AOSPA LKM (${branch} @ ${triple})`,
          inputs: {
            source_branch: branch,
            ksu_variant: "All",
            include_nomount: "true",
            kernel_ref: triple === "latest" ? "" : triple,
            draft_release: "true",
          },
        });
        if (dispatched.ok) {
          await stripAndNotify("lkm:go:", `AOSPA LKM All build started (${branch} @ ${triple})\nWorkflow: build-aospa-lkm.yml`, dispatched.actionsUrl, `Dispatched LKM (${branch})...`);
        } else {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Failed to dispatch LKM: ${String(dispatched.error || "unknown").slice(0, 140)}`, show_alert: true });
        }
        return;
      }

      if (data === "presets:list") {
        const view = renderPresetsMenu();
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("preset:ask:")) {
        const pid = data.slice("preset:ask:".length);
        const view = renderPresetConfirm(pid);
        if (!view) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown preset" });
          return;
        }
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("preset:go:")) {
        const pid = data.slice("preset:go:".length);
        const preset = getBuildPreset(pid);
        if (!preset) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown preset" });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: preset.workflow,
          label: preset.label,
          inputs: preset.inputs,
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `Build started: ${preset.label}`,
              `Workflow: ${preset.workflow}`,
              `Profile: ${preset.summary}`,
            ].join("\n"),
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Status", callback_data: "status:refresh" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Workflow dispatched" });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${dispatched.error}`.slice(0, 190),
            show_alert: true,
          });
        }
        return;
      }

      if (data === "ops:list") {
        const view = renderOpsMenu();
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("ops:ask:")) {
        const opId = data.slice("ops:ask:".length);
        const view = renderOpsConfirm(opId);
        if (!view) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown operation" });
          return;
        }
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("ops:go:")) {
        const opId = data.slice("ops:go:".length);
        const op = getOpsAction(opId);
        if (!op) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown operation" });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: op.workflow,
          label: op.label,
          inputs: op.inputs,
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `Operation started: ${op.label}`,
              `Workflow: ${op.workflow}`,
              `Action: ${op.summary}`,
            ].join("\n"),
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Health", callback_data: "health:refresh" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Operation dispatched" });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${dispatched.error}`.slice(0, 190),
            show_alert: true,
          });
        }
        return;
      }

      if (data === "health:refresh") {
        const view = await renderHealthMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data.startsWith("logs:")) {
        const runId = data.slice("logs:".length);
        if (!/^\d+$/.test(runId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID" });
          return;
        }
        const view = await renderLogsMessage(env, runId);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Loaded logs" });
        return;
      }

      if (data === "status:refresh") {
        const view = await renderStatusMessage(env);
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data === "latest:refresh" || data.startsWith("latest:r:")) {
        const filterQ = data.startsWith("latest:r:") ? data.slice("latest:r:".length) : "";
        const view = await renderLatestMessage(env, filterQ);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data === "queue:refresh") {
        const view = await renderQueueMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Queue updated" });
        return;
      }

      if (data.startsWith("queue:cancel:")) {
        const runId = data.slice("queue:cancel:".length);
        if (!/^\d+$/.test(runId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID", show_alert: true });
          return;
        }
        const res = await cancelWorkflowRun(env, runId);
        const view = await renderQueueMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: res.ok ? `Cancel requested for #${runId}` : `Failed: ${res.error}`,
          show_alert: !res.ok,
        });
        return;
      }

      if (data === "queue:dedup") {
        const repo = repoFromEnv(env);
        const runsRes = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=30`);
        if (!runsRes.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed to fetch runs (HTTP ${runsRes.status})`,
            show_alert: true,
          });
          return;
        }
        const payload = await runsRes.json().catch(() => ({}));
        const runs = Array.isArray(payload.workflow_runs) ? payload.workflow_runs : [];
        const stale = findStaleDuplicateRuns(runs);
        let cancelled = 0;
        for (const r of stale) {
          const res = await cancelWorkflowRun(env, r.id);
          if (res.ok) cancelled += 1;
        }
        const view = await renderQueueMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: stale.length === 0 ? "No stale duplicates found" : `Cancelled ${cancelled}/${stale.length} stale duplicate(s)`,
        });
        return;
      }

      if (data.startsWith("rb:list:")) {
        const filterQ = data.slice("rb:list:".length);
        const view = await renderRollbackMessage(env, filterQ);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data.startsWith("rb:ask:")) {
        const tag = data.slice("rb:ask:".length);
        const view = renderRollbackConfirm(tag, repoFromEnv(env));
        if (!view) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "Invalid or protected release tag.",
            show_alert: true,
          });
          return;
        }
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          parse_mode: view.parse_mode,
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("rb:repost:") || data.startsWith("rb:rebuild:")) {
        const isRepost = data.startsWith("rb:repost:");
        const tag = data.slice(isRepost ? "rb:repost:".length : "rb:rebuild:".length);
        if (!isValidRollbackTag(tag)) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "Invalid or protected release tag.",
            show_alert: true,
          });
          return;
        }
        const dispatchSpec = isRepost
          ? {
              workflow: "promote-release.yml",
              label: `Rollback Re-Post (${tag})`,
              inputs: { tag, send_public: "true", dry_run: "false", force: "true" },
            }
          : {
              workflow: "reproduce.yml",
              label: `Rollback Pinned Rebuild (${tag})`,
              inputs: { release_tag: tag, dry_run: "false" },
            };
        const dispatched = await dispatchWorkflow(env, dispatchSpec);
        if (dispatched.ok) {
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `Rollback started: ${dispatchSpec.label}\nWorkflow: ${dispatchSpec.workflow}`,
            disable_web_page_preview: true,
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Queue", callback_data: "queue:refresh" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Dispatched ${dispatchSpec.workflow}` });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }

      if (data.startsWith("rel:f:")) {
        const filterQ = data.slice("rel:f:".length);
        const view = await renderReleasesMessage(env, filterQ);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data.startsWith("diff:f:")) {
        const filterQ = data.slice("diff:f:".length);
        const view = await renderDiffMessage(env, filterQ);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data.startsWith("stats:f:")) {
        const filterQ = data.slice("stats:f:".length);
        const view = await renderStatsMessage(env, filterQ);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
        return;
      }

      if (data.startsWith("rel:ask:")) {
        const relId = data.slice("rel:ask:".length);
        if (!/^\d+$/.test(relId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid release ID" });
          return;
        }
        const view = await renderReleaseRebuildConfirm(env, relId);
        if (view.error) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: view.error.slice(0, 190),
            show_alert: true,
          });
          return;
        }
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("rel:go:")) {
        const relId = data.slice("rel:go:".length);
        if (!/^\d+$/.test(relId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid release ID" });
          return;
        }
        const repo = repoFromEnv(env);
        const relRes = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases/${encodeURIComponent(relId)}`);
        if (!relRes.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed to load release #${relId} (HTTP ${relRes.status})`.slice(0, 190),
            show_alert: true,
          });
          return;
        }
        const rel = await relRes.json();
        const parsed = parseRebuildCommand(String(rel.tag_name || "").trim());
        if (!parsed || parsed.error) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: (parsed && parsed.error ? parsed.error : "Invalid release tag").slice(0, 190),
            show_alert: true,
          });
          return;
        }
        const dispatched = await dispatchWorkflow(env, parsed);
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `Rebuild started: ${parsed.inputs.release_tag}`,
              `Workflow: reproduce.yml`,
            ].join("\n"),
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Status", callback_data: "status:refresh" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Rebuild dispatched" });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${dispatched.error}`.slice(0, 190),
            show_alert: true,
          });
        }
        return;
      }

      if (data.startsWith("cancel:")) {
        const runId = data.slice("cancel:".length);
        if (!/^\d+$/.test(runId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID" });
          return;
        }
        const res = await cancelWorkflowRun(env, runId);
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: res.ok ? "Cancel requested" : `Failed: ${res.error}`,
          show_alert: !res.ok,
        });
        const view = await renderStatusMessage(env);
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        return;
      }

      if (data.startsWith("draft:")) {
        const repo = repoFromEnv(env);
        if (data === "draft:list") {
          const view = await renderDraftsMessage(env);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        const parts = data.split(":");
        const act = String(parts[1] || "").trim();
        const relId = String(parts[2] || "").trim();
        if (!/^\d+$/.test(relId) || !["pask", "pgo", "dask", "dgo", "vgo"].includes(act)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid draft action or release ID.", show_alert: true });
          return;
        }

        if (act === "vgo") {
          const res = await applyReleaseVerification(env, { relId, clear: false, device: "", note: "" });
          if (!res.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: String(res.error || "Verification failed").slice(0, 190),
              show_alert: true,
            });
            return;
          }
          const view = await renderDraftsMessage(env);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            reply_markup: view.reply_markup,
          });
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Marked ${res.rel.tag_name || relId} as Tested on device.`,
          });
          return;
        }

        const found = await findReleaseByTagOrId(env, { relId });
        if (!found.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: String(found.error || "Release not found").slice(0, 190),
            show_alert: true,
          });
          return;
        }
        const rel = found.rel;
        const tag = String(rel.tag_name || "").trim();
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "Invalid or protected release tag.",
            show_alert: true,
          });
          return;
        }

        if (act === "pask") {
          const verified = parseVerifiedStamp(rel.body);
          const warnLine = verified
            ? `Device Verified (${escapeHtml(verified.date || "yes")}): <code>${escapeHtml(verified.device || "marble")}</code>`
            : "Warning: Not marked Verified on device yet (use /verify &lt;tag&gt; or tap Verify first if desired).";
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `<b>Confirm Promote Release</b>`,
              `Tag: <code>${escapeHtml(tag)}</code>`,
              warnLine,
              "",
              "This publishes the release to stable and uploads its ZIP to the public Telegram channel.",
            ].join("\n"),
            parse_mode: "HTML",
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Confirm Promote", callback_data: `draft:pgo:${rel.id}` },
                  { text: "Back", callback_data: "draft:list" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (act === "pgo") {
          const dispatched = await dispatchWorkflow(env, {
            workflow: "promote-release.yml",
            label: `Promote Release ${tag}`,
            inputs: { tag, send_public: "true", dry_run: "false", force: "false" },
          });
          if (!dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
            return;
          }
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `Promotion started: <code>${escapeHtml(tag)}</code>\nWorkflow: promote-release.yml`,
            parse_mode: "HTML",
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Back to Drafts", callback_data: "draft:list" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Promoting ${tag}...` });
          return;
        }

        if (rel.draft !== true) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Refused: '${tag}' is not a draft release (already published).`,
            show_alert: true,
          });
          return;
        }

        if (act === "dask") {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `<b>Confirm Delete Draft</b>`,
              `Tag: <code>${escapeHtml(tag)}</code>`,
              `Title: ${escapeHtml(rel.name || tag)}`,
              "",
              "This permanently removes the untested draft release from GitHub.",
            ].join("\n"),
            parse_mode: "HTML",
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Confirm Delete Draft", callback_data: `draft:dgo:${rel.id}` },
                  { text: "Cancel", callback_data: "draft:list" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }

        if (act === "dgo") {
          const delRes = await ghFetch(env, `/repos/${repo}/releases/${encodeURIComponent(rel.id)}`, {
            method: "DELETE",
          });
          if (!delRes.ok && delRes.status !== 204) {
            const hint =
              delRes.status === 403 || delRes.status === 401
                ? " Ensure GH_TOKEN has Contents: Read & write."
                : "";
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Delete failed (HTTP ${delRes.status}).${hint}`.slice(0, 190),
              show_alert: true,
            });
            return;
          }
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Deleted draft ${tag}` });
          const view = await renderDraftsMessage(env);
          const refreshedText = view.parse_mode === "HTML" ? view.text : escapeHtml(view.text);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `Deleted draft <code>${escapeHtml(tag)}</code>.\n\n${refreshedText}`,
            parse_mode: "HTML",
            reply_markup: view.reply_markup,
          });
          return;
        }
      }

      if (data.startsWith("cl:")) {
        if (data === "cl:menu") {
          const view = renderChangelogPicker();
          await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }
        if (data.startsWith("cl:v:")) {
          const targetKey = data.slice("cl:v:".length).trim();
          const view = await renderChangelogMessage(env, targetKey);
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: view.text,
            ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
            ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
          return;
        }
        if (data.startsWith("cl:pf:")) {
          const srcKey = data.slice("cl:pf:".length).trim().toLowerCase();
          if (!PREFLIGHT_ALLOWED_SOURCES.has(srcKey)) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Pre-flight is not supported for '${srcKey}'.`,
              show_alert: true,
            });
            return;
          }
          const dispatched = await dispatchWorkflow(env, {
            workflow: "preflight.yml",
            label: `Pre-Flight Guard (${srcKey})`,
            inputs: {
              device: "marble",
              kernel_source: srcKey,
              source_ref: "",
              susfs: "latest",
              extra_kconfig: "",
              notify_telegram: "true",
            },
          });
          if (!dispatched.ok) {
            await tgApi(env, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
              show_alert: true,
            });
            return;
          }
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `Pre-Flight Guard started (${srcKey}).\nWorkflow: preflight.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Pre-Flight started (${srcKey})` });
          return;
        }
      }

      const decoded = decodeState(data);
      if (!decoded) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Menu expired, run /build again." });
        return;
      }

      if (decoded.action === "go") {
        const payload = buildWorkflowPayload(decoded.state);
        const dispatched = await dispatchWorkflow(env, payload);
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: [
              `Build started: ${payload.label}`,
              `Workflow: ${payload.workflow}`,
            ].join("\n"),
            reply_markup: {
              inline_keyboard: [
                [
                  { text: "Open Actions", url: dispatched.actionsUrl },
                  { text: "Status", callback_data: "status:refresh" },
                ],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Workflow dispatched" });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${dispatched.error}`.slice(0, 190),
            show_alert: true,
          });
        }
        return;
      }

      const updated = decoded.action ? applyStateAction(decoded.state, decoded.action) : decoded.state;
      if (decoded.state.kind === "l" && decoded.action === "nm" && LKM_VARIANTS[decoded.state.vr] === "NoMount-only") {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "NoMount-only requires NoMount enabled.",
          show_alert: false,
        });
        return;
      }
      if (decoded.action && decoded.action.startsWith("m") && updated.m === decoded.state.m) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "At least 1 manager must stay enabled.",
          show_alert: false,
        });
        return;
      }
      const view = renderMenu(updated);
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
    } catch (err) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: `Error: ${sanitizeError(err, env)}`.slice(0, 190),
        show_alert: true,
      });
    }
  }
  return { handleMessage, handleCallback };
}
