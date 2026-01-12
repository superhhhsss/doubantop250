import requests
from bs4 import BeautifulSoup
import csv
import time
import re
from collections import Counter
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

class DoubanMovieSpider:
    def __init__(self):
        self.base_url = "https://movie.douban.com/top250"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Connection': 'keep-alive',
        }
        self.movies = []
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
    def get_page(self, start=0):
        """获取指定页面的内容"""
        url = f"{self.base_url}?start={start}&filter="
        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            response.encoding = 'utf-8'
            return response.text
        except Exception as e:
            print(f"获取页面失败 (start={start}): {e}")
            return None
    
    def parse_movie_list(self, html, max_workers=8):
        """解析电影列表页面"""
        soup = BeautifulSoup(html, 'html.parser')
        movie_items = soup.find_all('div', class_='item')
        movies = []
        detail_urls = []
        
        # 第一步：提取基本信息
        for item in movie_items:
            try:
                movie_info = {}
                
                # 电影名
                title_elem = item.find('span', class_='title')
                movie_info['电影名'] = title_elem.text.strip() if title_elem else ''

                # 电影详情页链接
                link_elem = item.find('a')
                detail_url = link_elem['href'] if link_elem else ''
                
                # 评分
                rating_elem = item.find('span', class_='rating_num')
                movie_info['评分'] = rating_elem.text.strip() if rating_elem else ''
                
                movies.append(movie_info)
                detail_urls.append(detail_url)
                
            except Exception as e:
                print(f"解析电影基本信息时出错: {e}")
                continue
        
        # 第二步：并发获取详细信息
        if detail_urls:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_index = {executor.submit(self.get_movie_detail, url): i 
                                  for i, url in enumerate(detail_urls) if url}
                
                for future in as_completed(future_to_index):
                    i = future_to_index[future]
                    try:
                        detail_info = future.result()
                        movies[i].update(detail_info)
                        print(f"已获取: {movies[i]['电影名']}")
                    except Exception as e:
                        print(f"获取详情失败 ({detail_urls[i]}): {e}")
                        movies[i].update({
                            '导演': '',
                            '主演': '',
                            '年份': '',
                            '国家': '',
                            '标签': '',
                            '影评': ''
                        })
        else:
            # 如果没有详情页链接，填充空值
            for movie_info in movies:
                movie_info.update({
                    '导演': '',
                    '主演': '',
                    '年份': '',
                    '国家': '',
                    '标签': '',
                    '影评': ''
                })
                
        return movies
    
    def get_movie_detail(self, url):
        """获取电影详情页信息"""
        detail_info = {
            '导演': '',
            '主演': '',
            '年份': '',
            '国家': '',
            '标签': '',
            '影评': ''
        }
        
        if not url:
            return detail_info
        
        # 为每个线程创建独立的session
        session = requests.Session()
        session.headers.update(self.headers)
            
        try:
            response = session.get(url, timeout=10)
            response.raise_for_status()
            response.encoding = 'utf-8'
            soup = BeautifulSoup(response.text, 'html.parser')
            
            info_elem = soup.find('div', id='info')
            if info_elem:
                info_text = info_elem.get_text()
                
                # 获取导演
                directors = []
                # 方法1: 通过查找"导演"标签
                director_spans = info_elem.find_all('span', class_='pl')
                for span in director_spans:
                    if '导演' in span.text:
                        next_span = span.find_next_sibling('span', class_='attrs')
                        if next_span:
                            director_links = next_span.find_all('a')
                            directors = [a.text.strip() for a in director_links]
                            break
                detail_info['导演'] = ' / '.join(directors) if directors else ''
                
                # 获取主演
                actors = []
                actor_spans = info_elem.find_all('span', class_='pl')
                for span in actor_spans:
                    if '主演' in span.text:
                        next_span = span.find_next_sibling('span', class_='attrs')
                        if next_span:
                            actor_links = next_span.find_all('a')
                            actors = [a.text.strip() for a in actor_links]
                            break

                # 如果方法1失败，尝试正则
                if not actors:
                    actor_match = re.search(r'主演[:\s]+([^\n]+)', info_text)
                    if actor_match:
                        actor_text = actor_match.group(1).strip()
                        actor_names = re.findall(r'([^/\s]+(?:\s+[^/\s]+)*)', actor_text)
                        actors = [a.strip() for a in actor_names[:5]]  # 最多取5个
                
                detail_info['主演'] = ' / '.join(actors) if actors else ''

                # 获取年份
                year_elem = soup.find('span', class_='year')
                if year_elem:
                    year_match = re.search(r'(\d{4})', year_elem.text)
                    if year_match:
                        detail_info['年份'] = year_match.group(1)
                # 获取国家
                country_spans = info_elem.find_all('span', class_='pl')
                for span in country_spans:
                    if '制片国家' in span.text or '国家' in span.text:
                        country_text = span.next_sibling
                        if country_text:
                            detail_info['国家'] = country_text.strip()
                            break
            # 获取标签（类型）
            genre_elems = soup.find_all('span', property='v:genre')
            genres = [elem.text for elem in genre_elems]
            detail_info['标签'] = ' / '.join(genres) if genres else ''
            
            # 获取首页影评
            # 方法1: 查找短评区域
            review_section = soup.find('div', id='hot-comments')
            if review_section:
                short_review = review_section.find('span', class_='short')
                if short_review:
                    detail_info['影评'] = short_review.text.strip()
            
            # 方法2: 查找评论链接
            if not detail_info['影评']:
                review_links = soup.find_all('a', href=re.compile(r'/review/\d+/'))
                if review_links:
                    review_url = urljoin(url, review_links[0]['href'])
                    review_text = self.get_review_text(review_url)
                    detail_info['影评'] = review_text
            
            # 方法3: 查找热门短评
            if not detail_info['影评']:
                hot_comments = soup.find_all('div', class_='comment')
                if hot_comments:
                    comment_text = hot_comments[0].find('span', class_='short')
                    if comment_text:
                        detail_info['影评'] = comment_text.text.strip()
            
            time.sleep(0.2)  # 减少延迟，加快速度
            
        except Exception as e:
            print(f"获取详情页信息失败 ({url}): {e}")
            
        return detail_info
    
    def get_review_text(self, review_url):
        """获取影评文本"""
        # 为每个线程创建独立的session
        session = requests.Session()
        session.headers.update(self.headers)
        try:
            response = session.get(review_url, timeout=10)
            response.raise_for_status()
            response.encoding = 'utf-8'
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # 查找影评内容
            review_content = soup.find('div', class_='review-content')
            if review_content:
                # 获取前200个字符作为摘要
                text = review_content.get_text().strip()
                return text[:200] + '...' if len(text) > 200 else text
        except:
            pass
        return ''
    
    def crawl_all(self, max_workers=8):
        """爬取所有250部电影"""
        print("开始爬取豆瓣电影Top250...")
        print(f"使用 {max_workers} 个线程并发爬取详情页...")
        
        for start in range(0, 250, 25):  # 每页25部，共10页
            print(f"\n正在爬取第 {start//25 + 1} 页 (start={start})...")
            html = self.get_page(start)
            
            if html:
                movies = self.parse_movie_list(html, max_workers=max_workers)
                self.movies.extend(movies)
                print(f"本页获取 {len(movies)} 部电影")
            else:
                print(f"第 {start//25 + 1} 页获取失败")
            
            time.sleep(1)  # 减少页面间延迟
        
        print(f"\n总共获取 {len(self.movies)} 部电影")
        return self.movies
    
    def save_to_csv(self, filename='douban_top250.csv'):
        """保存数据到CSV文件"""
        if not self.movies:
            print("没有数据可保存")
            return
        
        # 保存到CSV
        print(f"\n保存数据到 {filename}...")
        fieldnames = ['电影名', '导演', '主演', '年份', '国家', '评分', '标签', '影评']
        
        try:
            with open(filename, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(self.movies)
            
            print(f"数据已保存到 {filename}")
            print(f"共保存 {len(self.movies)} 条记录")
        except Exception as e:
            print(f"保存CSV文件时出错: {e}")
            import traceback
            traceback.print_exc()
    
    def analyze_statistics(self):
        """统计分析并打印前10个出现次数最多的导演、主演、国家、标签"""
        if not self.movies:
            print("没有数据可分析")
            return
        
        print("\n" + "="*50)
        print("统计分析结果")
        print("="*50)
        
        # 统计导演
        directors = []
        for movie in self.movies:
            director_str = movie.get('导演', '')
            if director_str:
                # 分割多个导演
                dirs = [d.strip() for d in director_str.split('/') if d.strip()]
                directors.extend(dirs)
        
        director_counter = Counter(directors)
        print("\n前10个出现次数最多的导演:")
        for i, (director, count) in enumerate(director_counter.most_common(10), 1):
            print(f"{i}. {director}: {count}次")
        
        # 统计主演
        actors = []
        for movie in self.movies:
            actor_str = movie.get('主演', '')
            if actor_str:
                # 分割多个主演
                acts = [a.strip() for a in actor_str.split('/') if a.strip()]
                actors.extend(acts)
        
        actor_counter = Counter(actors)
        print("\n前10个出现次数最多的主演:")
        for i, (actor, count) in enumerate(actor_counter.most_common(10), 1):
            print(f"{i}. {actor}: {count}次")
        
        # 统计国家
        countries = []
        for movie in self.movies:
            country_str = movie.get('国家', '')
            if country_str:
                # 分割多个国家
                country_list = [c.strip() for c in country_str.split('/') if c.strip()]
                countries.extend(country_list)
        
        country_counter = Counter(countries)
        print("\n前10个出现次数最多的国家:")
        for i, (country, count) in enumerate(country_counter.most_common(10), 1):
            print(f"{i}. {country}: {count}次")
        
        # 统计标签
        tags = []
        for movie in self.movies:
            tag_str = movie.get('标签', '')
            if tag_str:
                # 分割多个标签
                tag_list = [t.strip() for t in tag_str.split('/') if t.strip()]
                tags.extend(tag_list)
        
        tag_counter = Counter(tags)
        print("\n前10个出现次数最多的标签:")
        for i, (tag, count) in enumerate(tag_counter.most_common(10), 1):
            print(f"{i}. {tag}: {count}次")
        
        print("\n" + "="*50)

def main():
    spider = DoubanMovieSpider()
    
    # 爬取所有电影
    spider.crawl_all()
    
    # 保存到CSV
    spider.save_to_csv()
    
    # 统计分析
    spider.analyze_statistics()
    
    print("\n爬取完成！")

if __name__ == '__main__':
    main()

