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
  raw_df |>
    mutate(
      alg = fct_recode(factor(algorithm), !!!setNames(names(alg_label), alg_label)) |>
        fct_relevel(alg_niveis),
      op = fct_recode(factor(operation), !!!setNames(names(op_rotulo), op_rotulo)) |>
        fct_relevel(op_rotulo),
      var_f = fct_recode(factor(variant), Assembly = "asm", `Referência` = "ref") |>
        fct_relevel("Assembly", "Referência"),
      opt_f = fct_relevel(factor(optimization), "-O3", "-Os")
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
