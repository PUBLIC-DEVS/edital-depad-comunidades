"""Guia "O que analisar?" por requisito/anexo.

Conteúdo derivado do quadro oficial "Documentos e suas exigências" do edital,
usado como apoio ao analista e ao revisor. É material de orientação (não
substitui o edital) e é exibido em um popup por seção de documento.

A chave é o ``code`` do Requirement; se um requisito não tiver guia, o botão
simplesmente não aparece.
"""

ANALYSIS_GUIDE = {
    "ANEXO_I": {
        "doc": "Documento I — Requerimento de Participação",
        "points": [
            "Confirme que é o Anexo I (Requerimento de Participação) devidamente preenchido.",
            "Confira a assinatura eletrônica do representante legal (Gov.br ou certificado digital).",
            "Verifique se o CNPJ do requerimento é o CNPJ da candidatura (base do processo).",
        ],
        "note": "Assinatura obrigatória por Gov.br ou certificado digital.",
    },
    "ANEXO_II": {
        "doc": "Documento II — Ficha Cadastral da Entidade",
        "points": [
            "Confira o preenchimento completo da Ficha Cadastral: dados da entidade, "
            "quadro de pessoal e proposta de acolhimento.",
            "Verifique a assinatura eletrônica do representante legal (Gov.br ou certificado).",
            "Confira o CNPJ informado.",
        ],
    },
    "ANEXO_III": {
        "doc": "Documento III — Experiência Prévia da Entidade",
        "points": [
            "Exige-se experiência mínima de 3 anos em atividades relacionadas ao objeto do "
            "edital (admite-se aproveitar a experiência da matriz ou de filiais — item 4.21).",
            "Aceita-se UMA das modalidades: "
            "(a) declaração/atestado de Conselho de Políticas sobre Drogas (Estadual/Distrital/Municipal); "
            "(b) declaração/atestado de Secretaria com competência na área; "
            "(c) autodeclaração + cópias de contratos/termos de fomento ou colaboração com entes "
            "públicos, com comprovação de boa e regular execução (relatórios, atestados etc.); "
            "(d) atestado de capacidade técnica de pessoa jurídica de direito privado — somente "
            "para entidades que nunca tiveram contrato/parceria pública.",
            "Os documentos devem permitir identificar: entidade executora e CNPJ da unidade/local "
            "de acolhimento, serviços prestados, período de execução e compatibilidade com o objeto.",
        ],
        "note": "Assinatura eletrônica do emissor; na autodeclaração, do representante legal. "
        "O tempo de CNPJ não substitui a experiência.",
    },
    "ESTATUTO": {
        "doc": "Documento IV — Estatuto registrado (e alterações/consolidações)",
        "points": [
            "Objetivos, atividades e finalidades.",
            "Que não remunera vantagens ou benefícios.",
            "Entidade privada sem fins lucrativos.",
            "Regra de dissolução com transferência do patrimônio líquido a entidade congênere.",
            "Regras de admissão, demissão e exclusão e os direitos e deveres dos associados.",
            "Mandato da diretoria.",
            "Escrituração conforme as Normas Brasileiras de Contabilidade (NBC).",
        ],
        "note": "Deve estar registrado em cartório.",
    },
    "SICAF": {
        "doc": "Documento V — SICAF",
        "points": [
            "Verifique o SICAF no nível VI (seis níveis).",
            "Confira o registro no Sistema de Compras do Governo Federal (gov.br/compras).",
            "Confira o CNPJ e a vigência/validade.",
        ],
    },
    "ATA_ELEICAO": {
        "doc": "Documento VI — Ata de eleição do quadro dirigente atual",
        "points": [
            "Confira a ata de eleição do quadro dirigente atual.",
            "Verifique a data de vigência do mandato da atual diretoria.",
        ],
        "note": "Deve estar registrada em cartório.",
    },
    "ENDERECO_ENTIDADE": {
        "doc": "Documento VII — Funcionamento no endereço declarado",
        "points": [
            "Comprove que a entidade funciona no endereço declarado (comprovante de endereço "
            "do local de acolhimento).",
        ],
        "note": "Comprovante atualizado dos últimos 3 meses.",
    },
    "REPRESENTANTE_LEGAL": {
        "doc": "Documentos VIII e IX — Identificação e residência do representante legal",
        "points": [
            "Documento oficial de identificação com foto + CPF do representante legal; os dados "
            "devem corresponder aos da ata de eleição/posse (ou documento que comprove os poderes).",
            "Comprovante de residência do representante legal.",
        ],
        "note": "Comprovante de residência atualizado dos últimos 3 meses.",
    },
    "CNPJ_ENTIDADE": {
        "doc": "Documento X — Inscrição e situação cadastral no CNPJ",
        "points": [
            "Comprovante emitido no site da Receita Federal, da unidade executora (endereço do "
            "local de acolhimento), com inscrição ativa.",
            "Data de abertura igual ou superior a 3 anos.",
            "CNAE 87.20-4-99 (risco III) obrigatório, como primário ou secundário.",
        ],
        "note": "O tempo de abertura do CNPJ não substitui a comprovação de experiência "
        "de 3 anos (Anexo III).",
    },
    "CORPO_BOMBEIROS": {
        "doc": "Documento XI — Alvará/Declaração de Licença do Corpo de Bombeiros",
        "points": [
            "Alvará ou Declaração de Licença do Corpo de Bombeiros, com o CNPJ do local de acolhimento.",
            "Excepcionalmente, aceita-se protocolo acompanhado de declaração/certidão/manifestação "
            "da autoridade competente atestando aptidão para funcionar. Protocolo isolado não é aceito.",
        ],
        "note": "Isenções não são aceitas. Apresentar o documento definitivo quando emitido.",
    },
    "ALVARA_SANITARIO": {
        "doc": "Documento XII — Alvará ou Licença Sanitária",
        "points": [
            "Alvará ou Licença Sanitária, com o CNPJ do local de acolhimento.",
            "Excepcionalmente, aceita-se protocolo acompanhado de manifestação da autoridade "
            "sanitária atestando aptidão para funcionar. Protocolo isolado não é aceito.",
        ],
        "note": "Isenções não são aceitas. Apresentar o documento definitivo quando emitido.",
    },
    "ANEXO_IV": {
        "doc": "Documento XIII — Anexo IV (Programa de Acolhimento/Projeto Terapêutico)",
        "points": [
            "Programa de Acolhimento/Projeto Terapêutico elaborado conforme as diretrizes do Anexo IV.",
            "Assinado pelo representante legal e pelo responsável técnico da entidade.",
        ],
        "note": "Assinatura eletrônica por Gov.br ou certificado digital.",
    },
    "PLANTA_BAIXA": {
        "doc": "Documento XIV — Planta baixa das instalações",
        "points": [
            "Planta baixa com nome e endereço da entidade e o CNPJ do local de acolhimento.",
            "Assinada por responsável técnico com registro no conselho (CREA ou CAU).",
            "Deve conter as especificações do art. 14 da RDC Anvisa nº 29/2011.",
        ],
    },
}


def guide_for(requirement_code):
    """Retorna o guia do requisito ou ``None`` se não houver."""
    return ANALYSIS_GUIDE.get(requirement_code)
