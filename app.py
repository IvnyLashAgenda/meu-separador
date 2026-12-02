import streamlit as st
import pdfplumber
from pypdf import PdfWriter, PdfReader
import io
import re
import os
import datetime
import pandas as pd
import zipfile
import unicodedata

# Configuração estável do painel principal
st.set_page_config(page_title="Sistema Pro - Licitações", layout="wide")

# Arquivos de banco de dados locais para salvar suas informações
ARQUIVO_CERTIDOES = "dados_certidoes.csv"
ARQUIVO_CONTRATOS = "dados_contratos.csv"

def carregar_dados(arquivo, colunas):
    if os.path.exists(arquivo):
        try:
            df = pd.read_csv(arquivo)
            if 'Vencimento' in df.columns:
                df['Vencimento'] = pd.to_datetime(df['Vencimento']).dt.date
            for col in colunas:
                if col not in df.columns:
                    df[col] = None
            return df
        except Exception:
            return pd.DataFrame(columns=colunas)
    return pd.DataFrame(columns=colunas)

def salvar_dados(df, arquivo):
    df.to_csv(arquivo, index=False)

# Inicializa as tabelas na memória do sistema
if 'certidoes' not in st.session_state:
    st.session_state.certidoes = carregar_dados(ARQUIVO_CERTIDOES, ["Nome", "Link", "Vencimento"])
if 'contratos' not in st.session_state:
    st.session_state.contratos = carregar_dados(ARQUIVO_CONTRATOS, ["Cidade", "Contrato", "Modalidade", "Status"])

# --- COGNIÇÃO AVANÇADA PARA COMPROVANTES DO BANCO DO BRASIL E BRADESCO ---
# (FUNÇÃO ORIGINAL - USADA PELO BRADESCO - NÃO ALTERADA)
def buscar_nome_no_texto(texto):
    if not texto:
        return None
        
    padroes = [
        r"Favorecido:\s*([^\n]+)",
        r"Nome do favorecido:\s*([^\n]+)",
        r"Nome do Cliente:\s*([^\n]+)",
        r"Recebedor:\s*([^\n]+)",
        r"Nome:\s*([^\n]+)",
        r"BENEFICIÁRIO:\s*([^\n]+)",
        r"NOME DO FAVORECIDO\s*([^\n]+)"
    ]
    
    for padrao in padroes:
        resultado = re.search(padrao, texto, re.IGNORECASE)
        if resultado:
            nome = resultado.group(1).strip()
            # CORREÇÃO CRÍTICA AQUI: .strip() aplicado na string recortada, não na lista do split
            partes = re.split(r'(?:CPF:|CNPJ:|AGÊNCIA:|CONTA:)', nome, flags=re.IGNORECASE)
            nome = partes[0].strip()
            
            nome_limpo = re.sub(r'[\\/*?:"<>|]', "", nome).strip()
            if len(nome_limpo) > 2:
                return nome_limpo[:50].strip().upper()
    return None


# --- NOVAS FUNÇÕES PARA O BANCO DO BRASIL ---
def _limpar_nome_bb(nome):
    # corta quando começa outro campo ou quando há um grande vão (colunas do layout)
    nome = re.split(
        r'\s{4,}|\b(?:CPF|CNPJ|AGÊNCIA|AGENCIA|CONTA|BANCO|VALOR|DATA|CHAVE|INSTITUIÇÃO)\b',
        nome, flags=re.IGNORECASE
    )[0]
    nome = re.sub(r'\s+', ' ', nome)  # espaços duplos viram simples
    nome = re.sub(r'[\\/*?:"<>|]', "", nome).strip(" :-")
    return nome[:50].strip().upper() if len(nome) > 2 else None


def buscar_nome_bb(texto):
    if not texto:
        return None

    # 0) Transferência/poupança: "TRANSFERIDO PARA:" seguido de "CLIENTE: NOME"
    m = re.search(
        r"transferido\s+para\s*:?[\s\S]{0,500}?\bcliente[ \t]*:[ \t]*([^\n]+)",
        texto, re.IGNORECASE
    )
    if m:
        nome = _limpar_nome_bb(m.group(1))
        if nome:
            return nome

    # 1) Rótulo direto "Nome do favorecido"
    m = re.search(r"Nome\s+do\s+favorecido[ \t]*:?[ \t]*([^\n]+)", texto, re.IGNORECASE)
    if m:
        nome = _limpar_nome_bb(m.group(1))
        if nome:
            return nome

    # 2) "Nome:" ou "Cliente:" que aparece depois do cabeçalho Favorecido/Recebedor/Beneficiário
    cabecalho = None
    for m in re.finditer(r"(favorecido|benefici[áa]rio|recebedor|destinat[áa]rio)",
                         texto, re.IGNORECASE):
        cabecalho = m
    if cabecalho:
        m = re.search(r"\b(?:Nome|Cliente)[ \t]*:?[ \t]*([^\n]+)", texto[cabecalho.end():], re.IGNORECASE)
        if m:
            nome = _limpar_nome_bb(m.group(1))
            if nome:
                return nome

    # 3) Vários "Nome:"/"Cliente:" na página: o primeiro é o pagador, o último é o favorecido
    nomes = re.findall(r"\b(?:Nome|Cliente)[ \t]*:[ \t]*([^\n]+)", texto, re.IGNORECASE)
    if len(nomes) >= 2:
        return _limpar_nome_bb(nomes[-1])
    if len(nomes) == 1:
        return _limpar_nome_bb(nomes[0])

    return None


def buscar_nome_cliente(texto):
    """Último recurso: lê o campo 'CLIENTE:' (usa o último, que é o favorecido)."""
    if not texto:
        return None
    # nome na mesma linha: "CLIENTE: FULANO"
    achados = re.findall(r"cliente\s*:[ \t]*([^\n]+)", texto, re.IGNORECASE)
    nomes = [n for n in (_limpar_nome_bb(a) for a in achados) if n]
    # nome na linha de baixo: "CLIENTE:" e depois "FULANO"
    if not nomes:
        achados = re.findall(r"cliente\s*:?\s*\n\s*([^\n]+)", texto, re.IGNORECASE)
        nomes = [n for n in (_limpar_nome_bb(a) for a in achados) if n]
    # letras separadas por espaço: "C L I E N T E :"
    if not nomes:
        achados = re.findall(r"c\s*l\s*i\s*e\s*n\s*t\s*e\s*:[ \t]*([^\n]+)", texto, re.IGNORECASE)
        nomes = [n for n in (_limpar_nome_bb(a) for a in achados) if n]
    return nomes[-1] if nomes else None


def buscar_nome_universal(texto):
    if not texto:
        return None
    # limpa caracteres estranhos de PDF (espaço especial, ':' largo, caracteres invisíveis)
    texto = unicodedata.normalize("NFKC", texto)
    texto = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]", "", texto)
    # normaliza espaços para reconhecer "BANCO  DO  BRASIL" mesmo com layout largo
    cabecalho = re.sub(r"\s+", " ", texto.lower())[:500]

    # Bradesco: usa a função original (e o CLIENTE só se ela não achar nada)
    if "bradesco" in cabecalho:
        return buscar_nome_no_texto(texto) or buscar_nome_cliente(texto)

    # Banco do Brasil
    if "banco do brasil" in cabecalho or "bb.com.br" in cabecalho:
        return (buscar_nome_bb(texto)
                or buscar_nome_no_texto(texto)
                or buscar_nome_cliente(texto))

    # Banco não identificado
    return (buscar_nome_no_texto(texto)
            or buscar_nome_bb(texto)
            or buscar_nome_cliente(texto))


# --- BARRA LATERAL NATIVA DE NAVEGAÇÃO ---
with st.sidebar:
    st.title("💼 Sistema Pro")
    st.write("Escolha o módulo de operação:")
    opcao_menu = st.radio(
        "Navegação", 
        ["Separador de Comprovantes", "Controle de Certidões", "Cidades Ganhas (Contratos)"]
    )
    st.write("---")
    st.caption("Versão 6.1 • Cliente")

# --- CONTEÚDO DINÂMICO ---

if opcao_menu == "Separador de Comprovantes":
    st.title("📄 Separador Automático de Comprovantes")
    st.write("Insira o seu PDF para separar as páginas pelo nome puro do favorecido (Suporta Bradesco e Banco do Brasil).")
    
    uploaded_file = st.file_uploader("Escolha o arquivo PDF", type=["pdf"])

    if uploaded_file is not None:
        pdf_bytes = uploaded_file.read()
        
        if st.button("Processar e Separar Comprovantes"):
            zip_buffer = io.BytesIO()
            nomes_contagem = {}
            falhas = []
            
            with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf_leitor_texto:
                    pdf_recortador = PdfReader(io.BytesIO(pdf_bytes))
                    total_paginas = len(pdf_leitor_texto.pages)
                    barra_progresso = st.progress(0)
                    
                    for i in range(total_paginas):
                        pagina_plumber = pdf_leitor_texto.pages[i]
                        pagina_texto = pagina_plumber.extract_text(layout=True) or ""
                        
                        if len(pagina_texto.strip()) < 5:
                            pagina_texto = pagina_plumber.extract_text() or ""
                            
                        nome_favorecido = buscar_nome_universal(pagina_texto)
                        
                        if not nome_favorecido:
                            try:
                                nome_favorecido = buscar_nome_universal(pagina_plumber.extract_text() or "")
                            except Exception:
                                pass
                        
                        if not nome_favorecido:
                            try:
                                txt_pypdf = pdf_recortador.pages[i].extract_text() or ""
                                nome_favorecido = buscar_nome_universal(txt_pypdf)
                            except:
                                pass
                        
                        # DEPURAÇÃO: guarda o texto lido das páginas não detectadas
                        if not nome_favorecido:
                            falhas.append((i + 1, pagina_texto, len(pagina_plumber.images), len(pagina_plumber.chars)))
                            nome_favorecido = f"FAVORECIDO_NAO_DETECTADO_PAG_{i+1}"
                        
                        if nome_favorecido in nomes_contagem:
                            nomes_contagem[nome_favorecido] += 1
                            nome_arquivo = f"{nome_favorecido} {nomes_contagem[nome_favorecido]}.pdf"
                        else:
                            nomes_contagem[nome_favorecido] = 1
                            nome_arquivo = f"{nome_favorecido}.pdf"
                        
                        escritor = PdfWriter()
                        escritor.add_page(pdf_recortador.pages[i])
                        
                        pdf_pagina_buffer = io.BytesIO()
                        escritor.write(pdf_pagina_buffer)
                        pdf_pagina_buffer.seek(0)
                        
                        zip_file.writestr(nome_arquivo, pdf_pagina_buffer.read())
                        barra_progresso.progress((i + 1) / total_paginas)
            
            # guarda o resultado para continuar na tela depois do download
            st.session_state.resultado_zip = zip_buffer.getvalue()
            st.session_state.falhas = falhas

    # RESULTADO (fica visível mesmo depois de clicar em baixar)
    if st.session_state.get("resultado_zip"):
        st.success("🎉 Todos os comprovantes foram processados!")
        st.download_button(
            label="📥 Baixar Comprovantes Separados (.ZIP)",
            data=st.session_state.resultado_zip,
            file_name="comprovantes_organizados.zip",
            mime="application/zip"
        )
        
        falhas_salvas = st.session_state.get("falhas", [])
        if falhas_salvas:
            st.warning(
                f"⚠️ {len(falhas_salvas)} página(s) sem nome detectado. "
                "Abra cada uma abaixo e copie o texto para ajustar o sistema."
            )
            for pag, txt, n_img, n_chars in falhas_salvas:
                with st.expander(f"Texto lido na página {pag}"):
                    st.write(f"Caracteres de texto na página: **{n_chars}** | Imagens na página: **{n_img}**")
                    if n_chars == 0:
                        st.error("Esta página NÃO tem texto: é uma imagem. Seria preciso OCR.")
                    if txt.strip():
                        st.code(txt, language=None)
                        st.caption("Texto bruto (repr), para ver caracteres escondidos:")
                        st.code(repr(txt[:600]), language=None)

elif opcao_menu == "Controle de Certidões":
    st.title("📋 Painel de Controle de Certidões")
    st.write("Monitore os prazos de validade das certidões obrigatórias.")
    
    st.write("### ➕ Cadastrar Nova Certidão")
    nome_cert = st.text_input("Nome / Órgão Emissor")
    link_cert = st.text_input("URL / Link Direto de Acesso")
    venc_cert = st.date_input("Data de Vencimento Oficial", datetime.date.today())
    
    if st.button("Salvar Certidão no Banco"):
        if nome_cert:
            nova_cert = pd.DataFrame([{"Nome": nome_cert, "Link": link_cert, "Vencimento": venc_cert}])
            st.session_state.certidoes = pd.concat([st.session_state.certidoes, nova_cert], ignore_index=True)
            salvar_dados(st.session_state.certidoes, ARQUIVO_CERTIDOES)
            st.success("Certidão salva com sucesso!")
            st.rerun()
        else:
            st.error("Digite o nome da certidão.")
        
    st.write("---")
    st.write("### 🔍 Certidões Monitoradas")
    if not st.session_state.certidoes.empty:
        st.dataframe(st.session_state.certidoes, use_container_width=True)
    else:
        st.info("Nenhuma certidão cadastrada ainda.")

elif opcao_menu == "Cidades Ganhas (Contratos)":
    st.title("🏙️ Cidades Ganhas & Gestão de Contratos")
    st.write("Gerencie os contratos ativos por município.")
    
    st.write("### ➕ Adicionar Novo Contrato")
    cidade_contrato = st.text_input("Cidade")
    num_contrato = st.text_input("Número do Contrato")
    modalidade_contrato = st.selectbox("Modalidade", ["Pregão Eletrônico", "Dispensa", "Concorrência", "Inexigibilidade"])
    status_contrato = st.selectbox("Status Atual", ["Ativo", "Em Execução", "Finalizado", "Suspenso"])
    
    if st.button("Salvar Contrato"):
        if cidade_contrato and num_contrato:
            # Estrutura simplificada sem chaves aninhadas na declaração direta
            novo_contrato = pd.DataFrame(columns=["Cidade", "Contrato", "Modalidade", "Status"])
            novo_contrato.loc[0] = [cidade_contrato, num_contrato, modalidade_contrato, status_contrato]
            
            st.session_state.contratos = pd.concat([st.session_state.contratos, novo_contrato], ignore_index=True)
            salvar_dados(st.session_state.contratos, ARQUIVO_CONTRATOS)
            st.success("Contrato cadastrado com sucesso!")
            st.rerun()
        else:
            st.error("Preencha os campos obrigatórios (Cidade e Contrato).")
            
    st.write("---")
    st.write("### 📊 Contratos Cadastrados")
    if not st.session_state.contratos.empty:
        st.dataframe(st.session_state.contratos, use_container_width=True)
    else:
        st.info("Nenhum contrato cadastrado ainda.")
