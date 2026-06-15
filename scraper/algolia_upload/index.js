const algoliasearch = require('algoliasearch');
const fs = require('fs/promises');

const ALGOLIA_APP_ID = process.env.ALGOLIA_APP_ID || '';
const ALGOLIA_API_KEY = process.env.ALGOLIA_ADMIN_KEY || '';
const ALGOLIA_INDEX_NAME = process.env.ALGOLIA_INDEX_NAME || 'schemes';

const client = algoliasearch(ALGOLIA_APP_ID, ALGOLIA_API_KEY);
const index = client.initIndex(ALGOLIA_INDEX_NAME);

async function fetchData() {
    const raw = await fs.readFile('./data.json', 'utf-8');
    return JSON.parse(raw).data.hits.items;
}

function transformData(data) {
    return data.map((item, idx) => ({
        objectID: item.id || idx.toString(),
        ...item
    }));
}

async function dumpToAlgolia() {
    try {
        const data = await fetchData();
        const transformed = transformData(data);
        const response = await index.saveObjects(transformed);
        console.log('Data uploaded to Algolia:', response);
    } catch (err) {
        console.error('Failed to upload data:', err);
    }
}

dumpToAlgolia();
