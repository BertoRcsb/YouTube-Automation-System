# Handoff — fatos editoriais G11/G12

Base 8d76885, implementação e evidência locais. Nenhuma nova operação remota.

- G11: evidência de conclusão com intervalo real e canal próprio/publicado,
  exclusão explícita de dados inválidos, fallback histórico datado só para
  evidência ausente. Seis arquivos focados: 102 PASS, 1 skip legado (incluindo
  29 casos determinísticos da nova regressão). Integração API/CLI autenticada:
  NOT_RUN. P2: liveStreamingDetails de nível superior malformado e alcance da
  listagem de 25 itens.
- G12: 18 PASS, CLI daily em subprocesso real, storage/home temporários,
  credenciais/dotenv desabilitados, rede loopback, sem novos mocks. Campo
  pendente não herda fatos contraditórios; contexto explícito e histórico
  rotulado preservados. Gramática finita, sem inferência arbitrária. Sessão
  anterior verificada inalterada. Integração/produção remota: NOT_RUN.
- Gate de classificação exige regressões G11 e os nós CLI G12; workflow
  real-local --noconftest executa o arquivo G12. Nenhum gate anterior removido.
- Próximo: revisão do candidato integrado e CI remoto em commit autorizado,
  sem interpretar aprovação técnica como autorização de aplicação/publicação.
