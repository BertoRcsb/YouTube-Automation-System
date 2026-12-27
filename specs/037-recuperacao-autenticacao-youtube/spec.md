# Spec 037 — Recuperação de autenticação YouTube e Studio (N2)
Estado: implementação local autorizada; autenticação real/conta indisponível nos testes.

R1: Distinguir presença local, configuração ausente/inválida, backend/timeout, falha de transporte/quota/scope/cliente, token definitivamente revogado e canal incompatível. Só `invalid_grant` inequívoco é recomendação de reautorização (com autorização do dono); ausência real de configuração inicial tem fluxo separado.
R2: CLI canônica carrega dotenv sem override; imports não carregam o .env do dono. Provider explicitamente configurado e conjunto 1/2/3/4; conferir três chaves com sufixo correto sem expor valores, não trocar provider/conjunto. Local-only deve ser sem rede, sem decrypt quando `exists` permite, sem gravação, sem login.
R3: Preflight explícito opcional verifica conta autenticada por GET oficial existente, prazo global e erros classificados/sanitizados; zero escrita. Timeout/proxy/backend não implica login necessário. Nenhuma automação de iniciar gauth.
R4: configurar/JSON mantém `ok/required/next`, mas estado local separado, não indica login por falha e não exige arquivo de cliente OAuth quando credenciais locais pré-existentes. Legacy health/doctor não são prova remota.
R5: Runbook Edge/ChatGPT/WSL preserva sessão/perfil, tenta reconexão uma vez e retoma alvo por ID, snapshot e readback; não encerra tarefas alheias, não limpa cookies, não muda rede, não publica/trim.
R6: Testes reais isolados por subprocesso e providers descartáveis, sem mocks ou dados reais, sem rede para testes. Teste remoto NOT_RUN até autorização e ambiente próprios; não afirmar autenticado sem GET real.
