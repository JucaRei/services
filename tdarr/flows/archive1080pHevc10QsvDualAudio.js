"use strict";
/* eslint-disable no-template-curly-in-string */
/* eslint-disable import/prefer-default-export */
Object.defineProperty(exports, "__esModule", { value: true });
exports.details = void 0;

/**
 * Homelab Archive Flow (soyoz-qsv / nitro-qsv):
 * - Video: max 1080p (downscales >1080p preserving CinemaScope aspect ratio, never upscales),
 *          HEVC 10-bit (Main 10 / p010le) via Intel QSV (-global_quality 24, -preset slow).
 *          Already-HEVC or AV1 files <= 1080p keep original video untouched (copy).
 * - Audio: NEVER downmixes or removes surround tracks (preserves DTS / AC3 / EAC3 / PCM 7.1/5.1
 *          for Sony 7.1 Home Theater), and appends a companion AAC 2.0 (160k) track for
 *          PT/EN (or untagged) for 2-channel bedroom TV & headphones.
 * - Safety: .mkv container (keeps all subtitles), replaces original only if <= 98% size
 *           on video-reencoded branches.
 */
var details = function () {
  return {
    name: "Archive: Max 1080p HEVC 10-bit (QSV) + Dual Audio (7.1 + AAC 2.0)",
    description:
      "Menor arquivo possivel em 1080p HEVC 10-bit (Intel QSV ICQ 24, sem esticar CinemaScope e sem upscale). Preserva faixa surround original (DTS/AC3/EAC3/PCM 7.1/5.1) e adiciona faixa AAC 2.0 (160k) para TV 2 canais/fones.",
    tags: "1080p,hevc,10bit,qsv,dual-audio,7.1,archive",
    flowPlugins: [
      {
        name: "Input File",
        sourceRepo: "Community",
        pluginName: "inputFile",
        version: "1.0.0",
        id: "in_file",
        position: { x: 600, y: 0 },
      },
      {
        name: "Check Video Resolution (> 1080p?)",
        sourceRepo: "Community",
        pluginName: "checkVideoResolution",
        version: "1.0.0",
        id: "chk_res",
        position: { x: 600, y: 110 },
      },

      // --- RAMO A: > 1080p (4K / 1440p -> 1080p HEVC 10-bit QSV + Dual Audio) ---
      {
        name: "Begin Command (>1080p -> 1080p)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandStart",
        version: "1.0.0",
        id: "a_start",
        position: { x: 200, y: 260 },
      },
      {
        name: "Set Container (.mkv)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandSetContainer",
        version: "1.0.0",
        inputsDB: { container: "mkv", forceConform: "false" },
        id: "a_mkv",
        position: { x: 200, y: 360 },
      },
      {
        name: "HEVC QSV ICQ 24 (slow)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandSetVideoEncoder",
        version: "1.0.0",
        inputsDB: {
          outputCodec: "hevc",
          ffmpegPresetEnabled: "true",
          ffmpegPreset: "slow",
          ffmpegQualityEnabled: "true",
          ffmpegQuality: "24",
          hardwareEncoding: "true",
          hardwareType: "qsv",
          hardwareDecoding: "true",
          forceEncoding: "true",
        },
        id: "a_enc",
        position: { x: 200, y: 460 },
      },
      {
        name: "Scale 1080p (keep aspect) + 10-bit Main10",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandCustomArguments",
        version: "1.0.0",
        inputsDB: {
          inputArguments: "",
          outputArguments: "-vf scale_qsv=w=1920:h=-1:format=p010le -profile:v:0 main10",
        },
        id: "a_scale10",
        position: { x: 200, y: 560 },
      },
      {
        name: "Ensure AAC 2.0 PT (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "por",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "a_aud_pt",
        position: { x: 200, y: 660 },
      },
      {
        name: "Ensure AAC 2.0 EN (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "eng",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "a_aud_en",
        position: { x: 200, y: 760 },
      },
      {
        name: "Execute FFmpeg (>1080p)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandExecute",
        version: "1.0.0",
        id: "a_exec",
        position: { x: 200, y: 860 },
      },

      // --- RAMO B/C: <= 1080p (nunca faz upscale) ---
      {
        name: "Already HEVC?",
        sourceRepo: "Community",
        pluginName: "checkVideoCodec",
        version: "1.0.0",
        inputsDB: { codec: "hevc" },
        id: "chk_hevc",
        position: { x: 820, y: 260 },
      },
      {
        name: "Already AV1?",
        sourceRepo: "Community",
        pluginName: "checkVideoCodec",
        version: "1.0.0",
        inputsDB: { codec: "av1" },
        id: "chk_av1",
        position: { x: 620, y: 370 },
      },

      // --- RAMO B: <= 1080p nao-HEVC/AV1 (ex.: H.264 -> HEVC 10-bit QSV + Dual Audio) ---
      {
        name: "Begin Command (<=1080p H264->HEVC)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandStart",
        version: "1.0.0",
        id: "b_start",
        position: { x: 620, y: 480 },
      },
      {
        name: "Set Container (.mkv)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandSetContainer",
        version: "1.0.0",
        inputsDB: { container: "mkv", forceConform: "false" },
        id: "b_mkv",
        position: { x: 620, y: 580 },
      },
      {
        name: "HEVC QSV ICQ 24 (slow)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandSetVideoEncoder",
        version: "1.0.0",
        inputsDB: {
          outputCodec: "hevc",
          ffmpegPresetEnabled: "true",
          ffmpegPreset: "slow",
          ffmpegQualityEnabled: "true",
          ffmpegQuality: "24",
          hardwareEncoding: "true",
          hardwareType: "qsv",
          hardwareDecoding: "true",
          forceEncoding: "false",
        },
        id: "b_enc",
        position: { x: 620, y: 680 },
      },
      {
        name: "10-bit Main10 (QSV)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommand10BitVideo",
        version: "1.0.0",
        id: "b_10bit",
        position: { x: 620, y: 780 },
      },
      {
        name: "Ensure AAC 2.0 PT (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "por",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "b_aud_pt",
        position: { x: 620, y: 880 },
      },
      {
        name: "Ensure AAC 2.0 EN (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "eng",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "b_aud_en",
        position: { x: 620, y: 980 },
      },
      {
        name: "Execute FFmpeg (<=1080p)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandExecute",
        version: "1.0.0",
        id: "b_exec",
        position: { x: 620, y: 1080 },
      },

      // --- Validacao de tamanho para ramos re-encodados (A e B) ---
      {
        name: "Confirm Smaller File (1% - 98%)",
        sourceRepo: "Community",
        pluginName: "compareFileSizeRatio",
        version: "2.0.0",
        inputsDB: { greaterThan: "1", lessThan: "98" },
        id: "chk_size",
        position: { x: 410, y: 1200 },
      },

      // --- RAMO C: Ja e HEVC/AV1 <=1080p (copia video, so garante faixa AAC 2.0) ---
      {
        name: "Begin Command (Audio-only check)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandStart",
        version: "1.0.0",
        id: "c_start",
        position: { x: 1040, y: 480 },
      },
      {
        name: "Set Container (.mkv)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandSetContainer",
        version: "1.0.0",
        inputsDB: { container: "mkv", forceConform: "false" },
        id: "c_mkv",
        position: { x: 1040, y: 580 },
      },
      {
        name: "Ensure AAC 2.0 PT (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "por",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "c_aud_pt",
        position: { x: 1040, y: 680 },
      },
      {
        name: "Ensure AAC 2.0 EN (keep 7.1/5.1)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandEnsureAudioStream",
        version: "1.0.0",
        inputsDB: {
          audioEncoder: "aac",
          language: "eng",
          channels: "2",
          enableBitrate: "true",
          bitrate: "160k",
          enableSamplerate: "false",
        },
        id: "c_aud_en",
        position: { x: 1040, y: 780 },
      },
      {
        name: "Execute FFmpeg (Audio-only if needed)",
        sourceRepo: "Community",
        pluginName: "ffmpegCommandExecute",
        version: "1.0.0",
        id: "c_exec",
        position: { x: 1040, y: 880 },
      },

      // --- Substituicao final ---
      {
        name: "Replace Original File",
        sourceRepo: "Community",
        pluginName: "replaceOriginalFile",
        version: "1.0.0",
        id: "replace_ok",
        position: { x: 720, y: 1320 },
      },
    ],
    flowEdges: [
      { source: "in_file", sourceHandle: "1", target: "chk_res", targetHandle: null, id: "e_in_res" },

      // > 1080p -> Branch A
      { source: "chk_res", sourceHandle: "5", target: "a_start", targetHandle: null, id: "e_1440_a" },
      { source: "chk_res", sourceHandle: "6", target: "a_start", targetHandle: null, id: "e_4k_a" },
      { source: "chk_res", sourceHandle: "7", target: "a_start", targetHandle: null, id: "e_dci4k_a" },
      { source: "chk_res", sourceHandle: "8", target: "a_start", targetHandle: null, id: "e_8k_a" },

      // <= 1080p -> Check HEVC
      { source: "chk_res", sourceHandle: "1", target: "chk_hevc", targetHandle: null, id: "e_480_h" },
      { source: "chk_res", sourceHandle: "2", target: "chk_hevc", targetHandle: null, id: "e_576_h" },
      { source: "chk_res", sourceHandle: "3", target: "chk_hevc", targetHandle: null, id: "e_720_h" },
      { source: "chk_res", sourceHandle: "4", target: "chk_hevc", targetHandle: null, id: "e_1080_h" },
      { source: "chk_res", sourceHandle: "9", target: "chk_hevc", targetHandle: null, id: "e_other_h" },

      // Branch A chain
      { source: "a_start", sourceHandle: "1", target: "a_mkv", targetHandle: null, id: "e_a1" },
      { source: "a_mkv", sourceHandle: "1", target: "a_enc", targetHandle: null, id: "e_a2" },
      { source: "a_enc", sourceHandle: "1", target: "a_scale10", targetHandle: null, id: "e_a3" },
      { source: "a_scale10", sourceHandle: "1", target: "a_aud_pt", targetHandle: null, id: "e_a4" },
      { source: "a_aud_pt", sourceHandle: "1", target: "a_aud_en", targetHandle: null, id: "e_a5" },
      { source: "a_aud_en", sourceHandle: "1", target: "a_exec", targetHandle: null, id: "e_a6" },
      { source: "a_exec", sourceHandle: "1", target: "chk_size", targetHandle: null, id: "e_a7" },

      // Check HEVC / AV1 routing
      { source: "chk_hevc", sourceHandle: "1", target: "c_start", targetHandle: null, id: "e_hevc_c" },
      { source: "chk_hevc", sourceHandle: "2", target: "chk_av1", targetHandle: null, id: "e_nohevc_av1" },
      { source: "chk_av1", sourceHandle: "1", target: "c_start", targetHandle: null, id: "e_av1_c" },
      { source: "chk_av1", sourceHandle: "2", target: "b_start", targetHandle: null, id: "e_noav1_b" },

      // Branch B chain
      { source: "b_start", sourceHandle: "1", target: "b_mkv", targetHandle: null, id: "e_b1" },
      { source: "b_mkv", sourceHandle: "1", target: "b_enc", targetHandle: null, id: "e_b2" },
      { source: "b_enc", sourceHandle: "1", target: "b_10bit", targetHandle: null, id: "e_b3" },
      { source: "b_10bit", sourceHandle: "1", target: "b_aud_pt", targetHandle: null, id: "e_b4" },
      { source: "b_aud_pt", sourceHandle: "1", target: "b_aud_en", targetHandle: null, id: "e_b5" },
      { source: "b_aud_en", sourceHandle: "1", target: "b_exec", targetHandle: null, id: "e_b6" },
      { source: "b_exec", sourceHandle: "1", target: "chk_size", targetHandle: null, id: "e_b7" },

      // Size check -> Replace
      { source: "chk_size", sourceHandle: "1", target: "replace_ok", targetHandle: null, id: "e_sz_rep" },

      // Branch C chain (already HEVC/AV1 <= 1080p: copy video, ensure AAC 2.0)
      { source: "c_start", sourceHandle: "1", target: "c_mkv", targetHandle: null, id: "e_c1" },
      { source: "c_mkv", sourceHandle: "1", target: "c_aud_pt", targetHandle: null, id: "e_c2" },
      { source: "c_aud_pt", sourceHandle: "1", target: "c_aud_en", targetHandle: null, id: "e_c3" },
      { source: "c_aud_en", sourceHandle: "1", target: "c_exec", targetHandle: null, id: "e_c4" },
      { source: "c_exec", sourceHandle: "1", target: "replace_ok", targetHandle: null, id: "e_c5" },
    ],
  };
};
exports.details = details;
