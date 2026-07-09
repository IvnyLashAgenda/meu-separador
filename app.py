import streamlit as st
import pdfplumber
from pypdf import PdfWriter, PdfReader
import io
import re
import os
import datetime
import pandas as pd
import zipfile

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
            # Garante que colunas esperadas existam mesmo se o arquivo for antigo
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
def buscar_nome_no_texto(texto):
    if not texto:
        return None
        
    # Padrões específicos para capturar o nome do favorecido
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
            # Remove traços ou termos como "CPF:" que às vezes vêm na mesma linha do BB
            nome = re.split(r'(?:CPF:|CNPJ:|AGÊNCIA:|CONTA:)', nome, flags=re.IGNORECASE)[0].strip()
            # Limpa caracteres proibidos por arquivos de sistemas operacionais
            nome_limpo = re.sub(r'[\\/*?:"<>|]', "", nome)
            if len(nome_limpo) > 2:
                return nome_limpo[:50].strip().upper()
    return None

# --- BARRA LATERAL NATIVA DE NAVEGAÇÃO ---
with st.sidebar:
    st.title("💼 Sistema Pro")
    st.write("Escolha o módulo de operação:")
    opcao_menu = st.radio(
        "Navegação", 
        ["Separador de Comprovantes", "Controle de Certidões", "Cidades Ganhas (Contratos)"]
    )
    st.write("---")
    st.caption("Versão 5.3 • BB Otimizado")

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
            
            with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                # pdfplumber abre o arquivo com motor de extração de tabelas ocultas do BB
                with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf_leitor_texto:
                    pdf_recortador = PdfReader(io.BytesIO(pdf_bytes))
                    total_paginas = len(pdf_leitor_texto.pages)
                    barra_progresso = st.progress(0)
                    
                    for i in range(total_paginas):
                        # Método de leitura avançada por tabelas e texto estruturado
                        pagina_plumber = pdf_leitor_texto.pages[i]
                        pagina_texto = pagina_plumber.extract_text(layout=True) or ""
                        
                        # Se falhar o layout normal, tenta ler extraindo palavras soltas posicionado por linhas
                        if len(pagina_texto.strip()) < 5:
                            pagina_texto = pagina_plumber.extract_text() or ""
                            
                        nome_favorecido = buscar_nome_no_texto(pagina_texto)
                        
                        # Fallback de segurança usando o leitor secundário pypdf
                        if not nome_favorecido:
                            try:
                                txt_pypdf = pdf_recortador.pages[i].extract_text() or ""
                                nome_favorecido = buscar_nome_no_texto(txt_pypdf)
                            except:
                                pass
                        
                        # Se mesmo assim não achar o nome (ex: página em branco), dá o nome padrão da página
                        if not nome_favorecido:
                            nome_favorecido = f"FAVORECIDO_NAO_DETECTADO_PAG_{i+1}"
                        
                        # Evita arquivos com o mesmo nome se sobrescreverem
                        if nome_favorecido in nomes_contagem:
                            nomes_contagem[nome_favorecido] += 1
                            nome_arquivo = f"{nome_favorecido} {nomes_contagem[nome_favorecido]}.pdf"
                        else:
                            nomes_contagem[nome_favorecido] = 1
                            nome_arquivo = f"{nome_favorecido}.pdf"
                        
                        # Recorta a página e joga no ZIP
                        escritor = PdfWriter()
                        escritor.add_page(pdf_recortador.pages[i])
                        
                        pdf_pagina_buffer = io.BytesIO()
                        escritor.write(pdf_pagina_buffer)
                        pdf_pagina_buffer.seek(0)
                        
                        zip_file.writestr(nome_arquivo, pdf_pagina_buffer.read())
                        barra_progresso.progress((i + 1) / total_paginas)
                        
            st.success("🎉 Todos os comprovantes foram processados!")
            st.download_button(
                label="📥 Baixar Comprovantes Separados (.ZIP)",
                data=zip_buffer.getvalue(),
                file_name="comprovantes_organizados.zip",
                mime="application/zip"
            )

elif opcao_menu == "Controle de Certidões":
    st.title("📋 Painel de Controle de Certidões")
    st.write("Monitore os prazos de validade e guarde os links das certidões obrigatórias.")
    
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
    df_cert = st.session_state.certidoes
    if not df_cert.empty:
        st.dataframe(df_cert, use_container_width=True)
    else:
        st.info("Nenhuma certidão cadastrada ainda.")

elif opcao_menu == "Cidades Ganhas (Contratos)":
    st.title("🏙️ Cidades Ganhas & Gestão de Contratos")
    st.write("Gerencie os contratos ativos por município e modalidades licitatórias.")
    
    st.write("### ➕ Adicionar Novo Contrato")
    cidade_contrato = st.text_input("Cidade")
    num_contrato = st.text_input("Número do Contrato")
    modalidade_contrato = st.selectbox("Modalidade", ["Pregão Eletrônico", "Dispensa", "Concorrência", "Inexigibilidade"])
    status_contrato = st.selectbox("Status Atual", ["Ativo", "Em Execução", "Finalizado", "Suspenso"])
    
    if st.button("Salvar Contrato"):
        if cidade_contrato and num_contrato:
            novo_contrato = pd.DataFrame([{
                "Cidade": cidade_contrato,
                "Contrato": num_contrato,
                "Modalidade": modalidade_contrato,
                "Status": status_contracto if 'status_contracto' in locals() else status_contrato
            }])
            st.session_state.contratos = pd.concat([st.session_state.contratos, novo_contrato], ignore_index=True)
            salvar_dados(st.session_state.contratos, ARQUIVO_CONTRATOS)
            st.success("Contrato cadastrado com sucesso!")
            st.rerun()
        else:
            st.error("Preencha os campos obrigatórios (Cidade e Contrato).")
            
    st.write("---")
    st.write("### 📊 Contratos Cadastrados")
    df_contratos = st.session_state.contratos
    if not df_contratos.empty:
        st.dataframe(df_contratos, use_container_width=True)
    else:
        st.info("Nenhum contrato cadastrado ainda.")
