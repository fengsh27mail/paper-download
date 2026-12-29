#!/usr/bin/env python3
"""
增强版PubMed/DOI文献下载脚本
支持 PMID 与 DOI 混合输入，使用多种渠道和策略提高成功率
"""

import requests
import time
import os
import json
import csv
from pathlib import Path
from datetime import datetime
import argparse
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Tuple, Optional
import re
from bs4 import BeautifulSoup


def detect_id_type(id_str: str) -> str:
    """识别标识符类型：pmid / doi / unknown"""
    s = id_str.strip()
    if not s:
        return 'unknown'
    # 纯数字 → PMID
    if s.isdigit():
        return 'pmid'
    # 去掉常见前缀后判断 DOI
    body = s
    for prefix in ('doi:', 'DOI:', 'https://doi.org/', 'http://doi.org/',
                   'https://dx.doi.org/', 'http://dx.doi.org/'):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break
    # DOI 标准形态：10.xxxx/...
    if re.match(r'^10\.\d{4,9}/\S+$', body):
        return 'doi'
    return 'unknown'


def normalize_doi(doi: str) -> str:
    """规范化 DOI：去掉 URL / doi: 前缀，去除尾部标点"""
    s = doi.strip()
    for prefix in ('https://doi.org/', 'http://doi.org/',
                   'https://dx.doi.org/', 'http://dx.doi.org/', 'doi:', 'DOI:'):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    return s.strip().rstrip('.,;')


def sanitize_filename(id_str: str) -> str:
    """生成安全的文件名（DOI 含 / 需替换）"""
    safe = re.sub(r'[^\w\-.]', '_', id_str)
    return safe[:150]


class EnhancedPaperDownloader:
    """增强版文献下载器（支持 PMID + DOI）"""

    def __init__(self, output_dir: str, max_workers: int = 3, delay: float = 2.0):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.max_workers = max_workers
        self.delay = delay

        # 创建子目录
        self.pdf_dir = self.output_dir / "pdfs"
        self.pdf_dir.mkdir(exist_ok=True)

        self.log_dir = self.output_dir / "logs"
        self.log_dir.mkdir(exist_ok=True)

        # 配置日志
        log_file = self.log_dir / f"enhanced_download_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(log_file, encoding='utf-8'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

        # 创建会话
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        })

        # Sci-Hub镜像列表（定期更新）
        self.scihub_mirrors = [
            'https://sci-hub.se',
            'https://sci-hub.st',
            'https://sci-hub.ru',
            'https://sci-hub.ee',
            'https://sci-hub.ren',
            'https://sci-hub.wf'
        ]

        # 统计信息
        self.stats = {
            'total': 0,
            'success': 0,
            'failed': 0,
            'sources': {}
        }

    # ------------------------------------------------------------------
    # 标识符解析
    # ------------------------------------------------------------------
    def resolve_doi_to_pmid(self, doi: str) -> str:
        """DOI → PMID（NCBI ID converter）"""
        try:
            url = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
            params = {'ids': doi, 'format': 'json'}
            response = self.session.get(url, params=params, timeout=15)
            time.sleep(0.35)

            if response.status_code == 200:
                data = response.json()
                if 'records' in data and len(data['records']) > 0:
                    return data['records'][0].get('pmid', '')
        except Exception as e:
            self.logger.debug(f"DOI→PMID 失败 {doi}: {e}")
        return ''

    def resolve_pmid_to_doi(self, pmid: str) -> str:
        """PMID → DOI（备用，元数据里已有则不需要）"""
        try:
            url = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
            params = {'ids': pmid, 'format': 'json'}
            response = self.session.get(url, params=params, timeout=15)
            time.sleep(0.35)

            if response.status_code == 200:
                data = response.json()
                if 'records' in data and len(data['records']) > 0:
                    return data['records'][0].get('doi', '')
        except Exception as e:
            self.logger.debug(f"PMID→DOI 失败 {pmid}: {e}")
        return ''

    def get_metadata(self, pmid: str = '', doi: str = '') -> Dict:
        """获取文献元数据（优先 PMID / PubMed，DOI 走 Crossref 兜底）"""
        if pmid:
            meta = self._get_metadata_pubmed(pmid)
            if meta.get('title') != 'Unknown':
                return meta

        if doi:
            meta = self._get_metadata_crossref(doi)
            if meta.get('title') != 'Unknown':
                return meta

        return {'title': 'Unknown', 'authors': 'Unknown', 'journal': 'Unknown',
                'pub_date': 'Unknown', 'doi': doi}

    def _get_metadata_pubmed(self, pmid: str) -> Dict:
        """通过 PubMed esummary 获取元数据"""
        try:
            url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
            params = {'db': 'pubmed', 'id': pmid, 'retmode': 'json'}

            response = self.session.get(url, params=params, timeout=15)
            time.sleep(0.35)

            if response.status_code == 200:
                data = response.json()
                if 'result' in data and pmid in data['result']:
                    result = data['result'][pmid]

                    doi = ''
                    if 'elocationid' in result:
                        elocationid = result['elocationid']
                        if 'doi:' in elocationid.lower():
                            doi = elocationid.replace('doi:', '').replace('DOI:', '').strip()

                    for aid in result.get('articleids', []):
                        if aid.get('idtype') == 'doi':
                            doi = aid.get('value', doi)

                    return {
                        'title': result.get('title', 'Unknown')[:200],
                        'authors': self._extract_authors(result),
                        'journal': result.get('fulljournalname', result.get('source', 'Unknown')),
                        'pub_date': result.get('pubdate', 'Unknown'),
                        'doi': doi
                    }
        except Exception as e:
            self.logger.warning(f"获取 PubMed 元数据失败 PMID {pmid}: {e}")

        return {'title': 'Unknown', 'authors': 'Unknown', 'journal': 'Unknown',
                'pub_date': 'Unknown', 'doi': ''}

    def _get_metadata_crossref(self, doi: str) -> Dict:
        """通过 Crossref 获取元数据（DOI 无 PMID 时使用）"""
        try:
            url = f"https://api.crossref.org/works/{normalize_doi(doi)}"
            response = self.session.get(url, timeout=15, headers={
                'User-Agent': 'PaperDownloader/2.0 (mailto:research@example.com)'
            })
            time.sleep(0.35)

            if response.status_code == 200:
                msg = response.json().get('message', {})

                authors = []
                for a in msg.get('author', [])[:3]:
                    name = f"{a.get('given', '')} {a.get('family', '')}".strip()
                    if name:
                        authors.append(name)
                if len(msg.get('author', [])) > 3:
                    authors.append('et al.')

                pub_date = 'Unknown'
                for key in ('published-print', 'published-online', 'created'):
                    parts = msg.get(key, {}).get('date-parts', [[]])
                    if parts and parts[0]:
                        pub_date = '-'.join(str(x) for x in parts[0])
                        break

                title = msg.get('title', ['Unknown'])
                title = title[0] if isinstance(title, list) and title else 'Unknown'

                journal = msg.get('container-title', ['Unknown'])
                journal = journal[0] if isinstance(journal, list) and journal else 'Unknown'

                return {
                    'title': str(title)[:200],
                    'authors': '; '.join(authors) if authors else 'Unknown',
                    'journal': journal,
                    'pub_date': pub_date,
                    'doi': normalize_doi(doi)
                }
        except Exception as e:
            self.logger.warning(f"获取 Crossref 元数据失败 DOI {doi}: {e}")

        return {'title': 'Unknown', 'authors': 'Unknown', 'journal': 'Unknown',
                'pub_date': 'Unknown', 'doi': normalize_doi(doi)}

    def _extract_authors(self, result: Dict) -> str:
        """提取作者信息"""
        authors = []
        if 'authors' in result:
            authors = [author['name'] for author in result['authors'][:3]]
            if len(result['authors']) > 3:
                authors.append('et al.')
        return '; '.join(authors) if authors else 'Unknown'

    def get_pmcid(self, id_value: str) -> str:
        """通过 PMID 或 DOI 获取 PMCID"""
        try:
            url = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
            params = {'ids': id_value, 'format': 'json'}

            response = self.session.get(url, params=params, timeout=10)
            time.sleep(0.35)

            if response.status_code == 200:
                data = response.json()
                if 'records' in data and len(data['records']) > 0:
                    return data['records'][0].get('pmcid', '')
        except Exception as e:
            self.logger.debug(f"获取PMCID失败 {id_value}: {e}")

        return ''

    # ------------------------------------------------------------------
    # 各来源下载
    # ------------------------------------------------------------------
    def _save_pdf(self, response, filepath: Path) -> bool:
        """把响应内容保存为 PDF，校验大小"""
        try:
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            if filepath.exists() and filepath.stat().st_size > 1000:
                return True
            if filepath.exists():
                filepath.unlink()
        except Exception as e:
            self.logger.debug(f"保存 PDF 失败 {filepath}: {e}")
        return False

    def download_from_pmc(self, pmcid: str, filepath: Path) -> Tuple[bool, str]:
        """从PubMed Central下载PDF"""
        if not pmcid:
            return False, ''

        try:
            pmc_number = pmcid.replace('PMC', '')
            url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/PMC{pmc_number}/pdf/"

            response = self.session.get(url, timeout=30, stream=True)

            if response.status_code == 200 and 'application/pdf' in response.headers.get('Content-Type', ''):
                if self._save_pdf(response, filepath):
                    return True, str(filepath)
        except Exception as e:
            self.logger.debug(f"从PMC下载失败 {pmcid}: {e}")

        return False, ''

    def download_from_europepmc(self, pmcid: str, filepath: Path) -> Tuple[bool, str]:
        """从Europe PMC下载PDF"""
        if not pmcid:
            return False, ''

        try:
            pmc_number = pmcid.replace('PMC', '')
            url = "https://europepmc.org/backend/ptpmcrender.fcgi"
            params = {'accid': f'PMC{pmc_number}', 'blobtype': 'pdf'}

            response = self.session.get(url, params=params, timeout=30, stream=True)

            if response.status_code == 200 and len(response.content) > 1000:
                if self._save_pdf(response, filepath):
                    return True, str(filepath)
        except Exception as e:
            self.logger.debug(f"从EuropePMC下载失败 {pmcid}: {e}")

        return False, ''

    def download_from_unpaywall(self, doi: str, filepath: Path) -> Tuple[bool, str]:
        """从Unpaywall API获取开放获取链接"""
        if not doi:
            return False, ''

        try:
            url = f"https://api.unpaywall.org/v2/{normalize_doi(doi)}"
            params = {'email': 'research@example.com'}

            response = self.session.get(url, params=params, timeout=15)
            time.sleep(1)

            if response.status_code == 200:
                data = response.json()

                if data.get('is_oa', False):
                    best_oa = data.get('best_oa_location')
                    if best_oa and best_oa.get('url_for_pdf'):
                        pdf_url = best_oa['url_for_pdf']
                        pdf_response = self.session.get(pdf_url, timeout=30, stream=True)

                        if pdf_response.status_code == 200:
                            if self._save_pdf(pdf_response, filepath):
                                return True, str(filepath)

                    # 备用：url（HTML 落地页）中提取 PDF
                    if best_oa and best_oa.get('url'):
                        ok, path = self._try_extract_pdf_from_page(best_oa['url'], filepath)
                        if ok:
                            return True, path
        except Exception as e:
            self.logger.debug(f"从Unpaywall下载失败 DOI {doi}: {e}")

        return False, ''

    def _try_extract_pdf_from_page(self, page_url: str, filepath: Path) -> Tuple[bool, str]:
        """从落地页 HTML 中提取 PDF 链接并下载"""
        try:
            response = self.session.get(page_url, timeout=30, allow_redirects=True)
            if response.status_code != 200:
                return False, ''

            content_type = response.headers.get('Content-Type', '')
            if 'application/pdf' in content_type:
                if self._save_pdf(response, filepath):
                    return True, str(filepath)
                return False, ''

            if 'html' not in content_type and 'text' not in content_type:
                # 可能是 PDF 但 header 不标准
                if response.content[:5] == b'%PDF-':
                    if self._save_pdf(response, filepath):
                        return True, str(filepath)
                return False, ''

            soup = BeautifulSoup(response.content, 'html.parser')

            pdf_link = None
            iframe = soup.find('iframe', {'id': 'pdf'}) or soup.find('iframe')
            if iframe and iframe.get('src'):
                pdf_link = iframe['src']

            if not pdf_link:
                embed = soup.find('embed', {'type': 'application/pdf'})
                if embed and embed.get('src'):
                    pdf_link = embed['src']

            if not pdf_link:
                for link in soup.find_all('a', href=True):
                    href = link['href']
                    if '.pdf' in href.lower() or 'pdf' in link.get_text().lower():
                        pdf_link = href
                        break

            if not pdf_link:
                return False, ''

            if pdf_link.startswith('//'):
                pdf_link = 'https:' + pdf_link
            elif pdf_link.startswith('/'):
                from urllib.parse import urljoin
                pdf_link = urljoin(page_url, pdf_link)
            elif not pdf_link.startswith('http'):
                from urllib.parse import urljoin
                pdf_link = urljoin(page_url, pdf_link)

            pdf_response = self.session.get(pdf_link, timeout=30, stream=True)
            if pdf_response.status_code == 200 and self._save_pdf(pdf_response, filepath):
                return True, str(filepath)
        except Exception as e:
            self.logger.debug(f"页面 PDF 提取失败 {page_url}: {e}")
        return False, ''

    def download_from_scihub(self, identifiers: List[str], filepath: Path) -> Tuple[bool, str]:
        """从Sci-Hub下载PDF（增强版，尝试多个镜像 + 多个标识符）"""
        for mirror in self.scihub_mirrors:
            for identifier in identifiers:
                if not identifier:
                    continue
                try:
                    ident = identifier
                    # Sci-Hub 对 DOI 要用规范化形态
                    if detect_id_type(identifier) == 'doi':
                        ident = normalize_doi(identifier)

                    url = f"{mirror}/{ident}"
                    response = self.session.get(url, timeout=30, allow_redirects=True)

                    # 检查是否直接返回PDF
                    if 'application/pdf' in response.headers.get('Content-Type', '') or \
                            response.content[:5] == b'%PDF-':
                        if self._save_pdf(response, filepath):
                            return True, str(filepath)

                    # 尝试从HTML页面提取PDF链接
                    elif response.status_code == 200:
                        try:
                            soup = BeautifulSoup(response.content, 'html.parser')
                            pdf_link = None

                            # 方法1: 查找iframe
                            iframe = soup.find('iframe', {'id': 'pdf'})
                            if iframe and iframe.get('src'):
                                pdf_link = iframe['src']

                            # 方法2: 查找embed标签
                            if not pdf_link:
                                embed = soup.find('embed', {'type': 'application/pdf'})
                                if embed and embed.get('src'):
                                    pdf_link = embed['src']

                            # 方法3: 查找包含pdf的链接
                            if not pdf_link:
                                for link in soup.find_all('a', href=True):
                                    if '.pdf' in link['href'].lower():
                                        pdf_link = link['href']
                                        break

                            if pdf_link:
                                if pdf_link.startswith('//'):
                                    pdf_link = 'https:' + pdf_link
                                elif pdf_link.startswith('/'):
                                    pdf_link = mirror + pdf_link

                                pdf_response = self.session.get(pdf_link, timeout=30, stream=True)
                                if pdf_response.status_code == 200 and self._save_pdf(pdf_response, filepath):
                                    return True, str(filepath)
                        except Exception:
                            pass

                    time.sleep(2)  # 避免请求过快

                except Exception as e:
                    self.logger.debug(f"从{mirror}下载失败 (ID: {identifier}): {e}")
                    continue

        return False, ''

    # ------------------------------------------------------------------
    # 单篇处理
    # ------------------------------------------------------------------
    def download_paper(self, raw_id: str) -> Dict:
        """尝试从多个来源下载文献（支持 PMID / DOI）"""
        id_type = detect_id_type(raw_id)
        if id_type == 'doi':
            raw_id = normalize_doi(raw_id)

        self.logger.info(f"开始处理 {id_type.upper()}: {raw_id}")

        result = {
            'input_id': raw_id,
            'id_type': id_type,
            'pmid': '',
            'doi': '',
            'title': '',
            'authors': '',
            'journal': '',
            'pub_date': '',
            'pmcid': '',
            'success': False,
            'source': '',
            'filepath': '',
            'error': ''
        }

        if id_type == 'unknown':
            result['error'] = '无法识别的标识符（需要 PMID 纯数字或 DOI 形如 10.xxxx/yyy）'
            self.logger.warning(f"  ✗ {result['error']}: {raw_id}")
            return result

        try:
            pmid = raw_id if id_type == 'pmid' else ''
            doi = raw_id if id_type == 'doi' else ''

            # DOI 输入：先反查 PMID
            if id_type == 'doi':
                resolved = self.resolve_doi_to_pmid(doi)
                if resolved:
                    pmid = resolved
                    self.logger.info(f"  DOI → PMID: {pmid}")
                else:
                    self.logger.info(f"  DOI 未收录 PubMed，将直接用 DOI 下载")

            # PMID 输入：查 DOI
            if pmid and not doi:
                # get_metadata 会顺带取 DOI
                pass

            # 获取元数据
            metadata = self.get_metadata(pmid=pmid, doi=doi)
            result.update({
                'title': metadata.get('title', ''),
                'authors': metadata.get('authors', ''),
                'journal': metadata.get('journal', ''),
                'pub_date': metadata.get('pub_date', ''),
            })
            if metadata.get('doi'):
                doi = metadata['doi']
            result['pmid'] = pmid
            result['doi'] = doi

            # 获取PMCID（用 PMID 或 DOI 都可以）
            lookup_id = pmid or doi
            pmcid = self.get_pmcid(lookup_id) if lookup_id else ''
            result['pmcid'] = pmcid

            # 文件命名：优先 PMID，其次 DOI
            if pmid:
                filename = f"PMID_{pmid}.pdf"
            else:
                filename = f"DOI_{sanitize_filename(doi)}.pdf"
            filepath = self.pdf_dir / filename

            # 标识符列表（Sci-Hub 用，DOI 优先命中率更高）
            identifiers = []
            if doi:
                identifiers.append(doi)
            if pmid:
                identifiers.append(pmid)

            # 尝试从多个源下载（按优先级）
            sources = [
                ('PMC', lambda: self.download_from_pmc(pmcid, filepath)),
                ('EuropePMC', lambda: self.download_from_europepmc(pmcid, filepath)),
                ('Unpaywall', lambda: self.download_from_unpaywall(doi, filepath)),
                ('Sci-Hub', lambda: self.download_from_scihub(identifiers, filepath))
            ]

            for source_name, download_func in sources:
                # 无 PMCID 时跳过 PMC 系
                if source_name in ('PMC', 'EuropePMC') and not pmcid:
                    continue
                # 无 DOI 时跳过 Unpaywall
                if source_name == 'Unpaywall' and not doi:
                    continue

                self.logger.info(f"  尝试从 {source_name} 下载...")
                success, saved_path = download_func()

                if success:
                    result['success'] = True
                    result['source'] = source_name
                    result['filepath'] = saved_path
                    self.logger.info(f"  ✓ 成功从 {source_name} 下载")

                    self.stats['sources'][source_name] = self.stats['sources'].get(source_name, 0) + 1
                    break

                time.sleep(self.delay)

            if not result['success']:
                result['error'] = '无法从任何来源下载（可能需要订阅或其他特殊渠道）'
                self.logger.warning(f"  ✗ 下载失败: {result['error']}")

        except Exception as e:
            result['error'] = f'处理异常: {str(e)}'
            self.logger.error(f"  ✗ 处理异常 {raw_id}: {e}")

        return result

    # ------------------------------------------------------------------
    # 批量 / 输出
    # ------------------------------------------------------------------
    def batch_download(self, id_list: List[str]) -> List[Dict]:
        """批量下载文献"""
        self.stats['total'] = len(id_list)
        results = []

        n_pmid = sum(1 for x in id_list if detect_id_type(x) == 'pmid')
        n_doi = sum(1 for x in id_list if detect_id_type(x) == 'doi')
        n_bad = len(id_list) - n_pmid - n_doi

        self.logger.info(f"开始批量下载 {len(id_list)} 篇文献（增强模式）")
        self.logger.info(f"  PMID: {n_pmid} | DOI: {n_doi} | 无法识别: {n_bad}")
        self.logger.info(f"并发线程数: {self.max_workers}")
        self.logger.info(f"请求间隔: {self.delay} 秒")
        self.logger.info("=" * 60)

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_id = {executor.submit(self.download_paper, x): x for x in id_list}

            for i, future in enumerate(as_completed(future_to_id), 1):
                result = future.result()
                results.append(result)

                if result['success']:
                    self.stats['success'] += 1
                else:
                    self.stats['failed'] += 1

                progress = (i / len(id_list)) * 100
                self.logger.info(
                    f"进度: {i}/{len(id_list)} ({progress:.1f}%) | "
                    f"成功: {self.stats['success']} | 失败: {self.stats['failed']}"
                )
                self.logger.info("=" * 60)

        # 按输入顺序整理结果（便于对照）
        order = {x: i for i, x in enumerate(id_list)}
        for r in results:
            key = r['input_id']
            if r['id_type'] == 'doi':
                # normalize 后的 key
                pass
        results.sort(key=lambda r: order.get(
            r['input_id'],
            order.get(normalize_doi(r['input_id']), 10**9)
        ))

        return results

    def save_results(self, results: List[Dict], output_file: str):
        """保存结果到CSV文件"""
        csv_file = self.output_dir / output_file

        fieldnames = ['input_id', 'id_type', 'pmid', 'doi', 'title', 'authors',
                      'journal', 'pub_date', 'pmcid',
                      'success', 'source', 'filepath', 'error']
        with open(csv_file, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for result in results:
                writer.writerow(result)

        self.logger.info(f"结果已保存到: {csv_file}")
        return str(csv_file)

    def generate_report(self, results: List[Dict]) -> str:
        """生成下载报告"""
        report_file = self.output_dir / f"enhanced_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        total = self.stats['total'] or 1

        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("=" * 60 + "\n")
            f.write("增强版文献下载报告（PMID + DOI）\n")
            f.write("=" * 60 + "\n\n")

            f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

            f.write("下载统计:\n")
            f.write(f"  总计: {self.stats['total']} 篇\n")
            f.write(f"  成功: {self.stats['success']} 篇 ({self.stats['success']/total*100:.1f}%)\n")
            f.write(f"  失败: {self.stats['failed']} 篇 ({self.stats['failed']/total*100:.1f}%)\n\n")

            if self.stats['sources']:
                f.write("下载来源分布:\n")
                for source, count in sorted(self.stats['sources'].items(), key=lambda x: x[1], reverse=True):
                    f.write(f"  {source}: {count} 篇\n")
                f.write("\n")

            f.write("失败文献列表:\n")
            failed_papers = [r for r in results if not r['success']]
            if failed_papers:
                for paper in failed_papers:
                    f.write(f"  {paper['id_type'].upper()}: {paper['input_id']}\n")
                    if paper.get('pmid'):
                        f.write(f"    PMID: {paper['pmid']}\n")
                    if paper.get('doi'):
                        f.write(f"    DOI: {paper['doi']}\n")
                    f.write(f"    标题: {paper['title']}\n")
                    f.write(f"    错误: {paper['error']}\n\n")
            else:
                f.write("  无\n")

            f.write("=" * 60 + "\n")

        self.logger.info(f"报告已生成: {report_file}")
        return str(report_file)


# ----------------------------------------------------------------------
# 输入解析
# ----------------------------------------------------------------------
def load_id_list(file_path: str) -> List[str]:
    """从文件加载 PMID / DOI 列表（每行一个，自动识别；支持 # 注释）"""
    id_list = []
    seen = set()

    with open(file_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            # 去掉行内注释
            if '#' in line:
                line = line.split('#', 1)[0].strip()
            if not line:
                continue

            # 兼容逗号 / 分号 / Tab 分隔的多列
            parts = re.split(r'[,;\t]+', line)
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                key = part.lower() if detect_id_type(part) == 'doi' else part
                if key not in seen:
                    seen.add(key)
                    id_list.append(part)

    return id_list


def main():
    parser = argparse.ArgumentParser(
        description='增强版文献批量下载工具（支持 PMID 和 DOI 混合输入）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 从文件批量下载（每行一个 PMID 或 DOI）
  python3 enhanced_download.py ids.txt

  # 直接传 DOI / PMID
  python3 enhanced_download.py 10.1038/s41586-021-03819-2 34997313

  # 文件 + 临时追加
  python3 enhanced_download.py ids.txt 10.1093/nar/gkaa1074 -o ./out

输入文件格式（可混合）:
  34997313
  10.1038/s41586-021-03819-2
  doi:10.1093/nar/gkaa1074
  https://doi.org/10.1016/j.cell.2021.04.001   # 行内注释
"""
    )
    parser.add_argument('inputs', nargs='+',
                        help='输入文件路径 和/或 直接的 PMID/DOI')
    parser.add_argument('-o', '--output', default='./enhanced_downloads',
                        help='输出目录（默认：./enhanced_downloads）')
    parser.add_argument('-w', '--workers', type=int, default=2,
                        help='并发线程数（默认：2，建议1-3）')
    parser.add_argument('-d', '--delay', type=float, default=2.0,
                        help='请求间隔时间/秒（默认：2.0）')

    args = parser.parse_args()

    # 收集所有标识符：文件 + 命令行直接给的 ID
    id_list: List[str] = []
    seen = set()

    def _add(x: str):
        x = x.strip()
        if not x:
            return
        if detect_id_type(x) == 'doi':
            x = normalize_doi(x)
            key = x.lower()
        else:
            key = x
        if key not in seen:
            seen.add(key)
            id_list.append(x)

    for item in args.inputs:
        if os.path.isfile(item):
            print(f"正在加载列表文件: {item}")
            for x in load_id_list(item):
                _add(x)
        else:
            # 当作单个标识符
            if detect_id_type(item) == 'unknown':
                # 可能是写错的文件路径
                print(f"⚠ 跳过无法识别的输入（既不是文件也不是 PMID/DOI）: {item}")
            else:
                _add(item)

    n_pmid = sum(1 for x in id_list if detect_id_type(x) == 'pmid')
    n_doi = sum(1 for x in id_list if detect_id_type(x) == 'doi')
    print(f"共加载 {len(id_list)} 个标识符（PMID: {n_pmid}, DOI: {n_doi}）\n")

    if not id_list:
        print("错误：未找到有效的 PMID 或 DOI")
        return

    # 创建下载器
    downloader = EnhancedPaperDownloader(
        output_dir=args.output,
        max_workers=args.workers,
        delay=args.delay
    )

    # 执行批量下载
    results = downloader.batch_download(id_list)

    # 保存结果
    csv_file = downloader.save_results(results, 'enhanced_results.csv')

    # 生成报告
    report_file = downloader.generate_report(results)

    print("\n" + "=" * 60)
    print("增强版下载完成！")
    print(f"成功: {downloader.stats['success']}/{downloader.stats['total']}")
    print(f"结果文件: {csv_file}")
    print(f"报告文件: {report_file}")
    print(f"PDF目录: {downloader.pdf_dir}")
    print("=" * 60)


if __name__ == "__main__":
    main()
