# =============================================================================
# helpers.R — Utilitários de diretórios e carregamento tidy para analise.qmd
# =============================================================================

OP_ROTULO <- c(keygen = "KeyGen", encaps = "Encaps", decaps = "Decaps", msgcrypt = "MsgCrypt")

encontrar_raiz <- function(inicio = getwd()) {
  root <- normalizePath(inicio, winslash = "/")
  while (!dir.exists(file.path(root, "data", "experiments")) && dirname(root) != root) {
    root <- dirname(root)
  }
  root
}

configurar_diretorios <- function(root = encontrar_raiz()) {
  results_env <- Sys.getenv("RESULTS_DIR", "")
  results_dir <- if (nzchar(results_env)) {
    if (grepl("^(/|[A-Za-z]:)", results_env)) results_env else file.path(root, results_env)
  } else {
    file.path(root, "data", "results")
  }
  dirs <- list(
    root  = root,
    exp   = file.path(root, "data", "experiments"),
    out   = file.path(results_dir, "processed"),
    fig   = file.path(results_dir, "figures"),
    tab   = file.path(results_dir, "tables"),
    slide = file.path(results_dir, "figures", "slides"),
    tmp   = file.path(results_dir, ".cache", "tikz")
  )
  for (d in dirs[c("out", "fig", "tab", "slide", "tmp")]) {
    dir.create(d, recursive = TRUE, showWarnings = FALSE)
  }
  dirs
}

preparar_bench_df <- function(raw_df, alg_label = LABEL, op_rotulo = OP_ROTULO) {
  alg_niveis <- unname(alg_label)
  out <- raw_df |>
    mutate(
      alg = fct_recode(factor(algorithm), !!!setNames(names(alg_label), alg_label)) |>
        fct_relevel(alg_niveis),
      op = fct_recode(factor(operation), !!!setNames(names(op_rotulo), op_rotulo)) |>
        fct_relevel(op_rotulo),
      var_f = fct_recode(factor(variant), Assembly = "asm", `Referência` = "ref") |>
        fct_relevel("Assembly", "Referência"),
      opt_f = fct_relevel(factor(optimization), "-O3", "-Os"),
      payload_grp = coalesce(as.integer(payload_bytes), 0L)
    ) |>
    group_by(algorithm, variant, optimization, operation, payload_grp) |>
    mutate(
      cell_lat_med = median(t_exec_ms, na.rm = TRUE),
      extra_shake = (operation %in% c("keygen", "encaps", "decaps")) &
        (algorithm == "kyber512") &
        ((t_exec_ms - cell_lat_med) / cell_lat_med > 0.005)
    )

  if ("power_mw_mean" %in% names(out)) {
    out <- out |>
      mutate(
        cell_pwr_med = median(power_mw_mean[!extra_shake], na.rm = TRUE),
        cell_pwr_mad = 1.4826 * median(abs(power_mw_mean[!extra_shake] - cell_pwr_med), na.rm = TRUE),
        rail_shift = !is.na(power_mw_mean) & !is.na(cell_pwr_med) &
          (abs(power_mw_mean - cell_pwr_med) > pmax(0.50, 3.5 * coalesce(cell_pwr_mad, 0)))
      )
  } else {
    out <- out |>
      mutate(cell_pwr_med = NA_real_, cell_pwr_mad = NA_real_, rail_shift = FALSE)
  }

  out |>
    ungroup() |>
    mutate(
      clean_lat = !is.na(t_exec_ms) & !extra_shake,
      clean_energy = if ("energy_uj" %in% names(out)) {
        !is.na(energy_uj) & !extra_shake & !rail_shift
      } else {
        FALSE
      }
    )
}

preparar_flash_df <- function(raw_flash, alg_label = LABEL) {
  alg_niveis <- unname(alg_label)
  raw_flash |>
    mutate(
      alg = fct_recode(factor(algorithm), !!!setNames(names(alg_label), alg_label)) |>
        fct_relevel(alg_niveis),
      var_f = fct_relevel(factor(variant), "asm", "ref"),
      opt_f = fct_relevel(factor(optimization), "-O3", "-Os")
    )
}
