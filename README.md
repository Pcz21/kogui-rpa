# Kogui RPA | Agendamentos
Projeto do teste de Desenvolvedor RPA Trainee/Júnior. Python 3.12, Selenium, FastAPI, APScheduler e SQLite.

## Rodar no Windows (PowerShell)
1. Instale Python 3.12 ou 3.13 e Google Chrome ou Microsoft Edge. Extraia o ZIP e abra o terminal dentro de kogui-rpa.
2. Execute:

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    Copy-Item .env.example .env
    .\.venv\Scripts\python.exe -m pytest -q
    .\.venv\Scripts\python.exe -m uvicorn rpa.api:app --workers 1

3. Abra http://127.0.0.1:8000/docs. Em **POST /execucoes**, clique em Try it out e Execute. Deve retornar 202 e IDExecucao. Rode **GET /execucoes/{IDExecucao}** com esse ID e aguarde o status SUCESSO ou FALHA. Consulte **GET /metricas**. A demo usa 10 pacientes fictícios e não faz rede nem abre Chrome. Reiniciar a aplicação repõe a fila fictícia, mas não apaga o histórico SQLite.

## Validar na plataforma da Kogui
1. Pare a demo com Ctrl+C. No .env: RPA_MODE=kogui, RPA_PROTOCOL com o GUID recebido no e-mail, RPA_DB=data/kogui.sqlite3, RPA_HEADLESS=0, RPA_MAX_ITEMS=1 e RPA_ENABLE_SCHEDULER=0. Não compartilhe o .env com ninguém. RPA_BASE_URL fica como no exemplo. ChromeDriver é localizado pelo Selenium Manager; se precisar, informe o executável correspondente em CHROMEDRIVER.
2. Suba a API de novo, rode um POST e acompanhe o navegador configurado. Confira consulta e baixa do mesmo item; examine o detalhe da execução. O fluxo do desafio foi validado no Edge. A tabela final mostrou dez consultas e a API confirmou zero pendentes. Para revisar a rodada concluída, consulte VALIDACAO.md. Quando o robô não consegue afirmar se a consulta já existe, ele prefere registrar falha a duplicar.
3. Após confirmar o primeiro item, pare o servidor. Use RPA_MAX_ITEMS=0 (sem limite) e RPA_ENABLE_SCHEDULER=1 (uma execução a cada 30 minutos) e suba de novo. Dispare o restante manualmente pelo POST e confira histórico, métricas, fila zerada e dados corretos na plataforma. O projeto não chama a rota de reset.
4. Revise git status e git diff --cached antes de publicar. Só publique código e arquivos de configuração fictícios; não suba o protocolo, banco, logs, prints, PDF do teste ou dados da fila. Depois envie o link do GitHub público conforme orientação do recrutador.

## Decisões de projeto
- A API responde sem esperar o robô concluir. Um único processo Uvicorn compartilha o mesmo bloqueio entre o disparo manual e o agendado. **Não execute com vários workers**: o Lock só existe em memória.
- SQLite guarda a execução e os itens em tabelas relacionadas. O campo Paciente guarda um identificador local pseudonimizado (Item + Ordem); é suficiente para reconciliar a execução com a fila sem divulgar nomes.
- A fila só recebe baixa após confirmação na tela, inclusive quando a consulta já existia. Erro de um item não aborta o lote. A retentativa configurável vale só para timeout/rede/5xx da API da fila. O agendamento no navegador não é repetido às cegas.
- As métricas são para as execuções gravadas no banco; a taxa de sucesso é percentual dos itens processados. As execuções automáticas usam origem AGENDADA.
- Dockerfile e Compose foram preparados como opcionais, sem teste de build neste ambiente. Com .env configurado, o comando é docker compose up --build. No container use RPA_HEADLESS=1. O Compose fixa a porta no endereço local. Se o Chromium não iniciar por restrições ao sandbox no seu Docker, use primeiro a validação sem Docker.
- Opcional não incluído: PostgreSQL e screenshots automáticos. Os testes usam SQLite e interface simulada. Não divulgar evidência com nomes.
Para usar Microsoft Edge no Windows, defina `RPA_BROWSER=edge` no `.env`. Chrome continua como navegador padrão.
