# Solar — Processos Internos v0.2

Aplicação interna para controle operacional de:

- quebra de vasilhames;
- queda/desabamento de produtos;
- recuperáveis e reembalagem;
- dashboard e exportação Excel.

Este projeto é independente do produto comercial **Zero Perdas**. Não compartilha nome, base de dados, identidade ou finalidade com ele.

## Executar no Windows

1. Extraia o ZIP em uma pasta nova.
2. Execute `run.bat`.
3. Aguarde aparecer `Uvicorn running on http://0.0.0.0:8000`.
4. Abra `http://localhost:8000`.

## Acesso de demonstração

As caixas de login começam vazias e o sistema não entra sem credenciais válidas.

- Gestor: `gestor@solar.local` / `Gestor123!`
- Operador: `operador@solar.local` / `Operador123!`
- Reembalagem: `reembalagem@solar.local` / `Reembala123!`

## Fluxos de produto

### Quebra de vasilhame

Exibe apenas o catálogo de tipos de vasilhame:

- Garrafas de KS 290 mL;
- Garrafas de LS 1 L;
- Garrafa Cerveja 600 mL.

O gestor pode acrescentar outros tipos na Administração.

### Queda/desabamento de produtos

Exibe a base corporativa completa de SKUs importada pelo gestor por Excel ou CSV.

Caminho: `Administração → Base corporativa de SKUs`.

A tela também permite baixar um modelo de planilha. O importador reconhece variações comuns de cabeçalhos como:

- código, material, SKU, código do material;
- descrição, produto, descrição do material;
- EAN, GTIN, código de barras;
- categoria, família, grupo.

Para garantir compatibilidade total com o arquivo real de KPIs da fábrica, envie essa planilha para validação do mapeamento de colunas.

## Testes

```bash
pytest -q
```

Valida login, catálogos, criação idempotente, código R, reembalagem parcial, conflito de versão, dashboard e Excel.
