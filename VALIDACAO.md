# Validação desta versão
- Seis testes automatizados passaram: fluxo local de 10 itens, 409 durante execução, agendamento automático, falha de baixa sem duplicar, timeout sem remover item e contrato básico da fila.
- Servidor Uvicorn rodado localmente: Swagger HTTP 200, POST 202, 10 itens concluídos no modo demo, taxa de sucesso 100%.
- Em 12/12/2026, os adaptadores Selenium e HTTP foram executados no Windows com Edge visível. O primeiro item foi confirmado e baixado individualmente. Na segunda rodada, cada uma das nove consultas restantes foi localizada na tabela antes da baixa. A tela final mostrou dez consultas e a API retornou zero pendentes e dez removidos. O limite de nove valeu apenas para essa execução. O .env local ficou com limite de um item e agendador desligado.
- Docker: arquivos de configuração incluídos; build não validado. Prazo da entrega: 14/12/2026. Não há horário confirmado.
